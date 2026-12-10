// Sign-in with a one-time code emailed by Cognito. No passwords.
//
// The page talks to Cognito's API directly (it needs no SDK for four calls):
//   new address:      SignUp -> code emailed -> ConfirmSignUp -> InitiateAuth with its session -> tokens
//   existing address: InitiateAuth (USER_AUTH, EMAIL_OTP) -> code emailed -> RespondToAuthChallenge -> tokens
// Only addresses on the allowed domain can sign up (Cognito's pre sign-up trigger refuses the rest),
// and the API checks the domain again on every call.
//
// Run locally (npm run dev), there is no Cognito: the local API names the user itself.

export interface PortalConfig {
  region: string;
  userPoolClientId: string;
  allowedEmailDomain: string;
}

export interface Session {
  email: string;
  idToken: string;
  expiresAt: number; // ms since epoch
}

export const LOCAL = import.meta.env.DEV;

let config: PortalConfig | null = null;

export async function loadConfig(): Promise<PortalConfig> {
  if (!config) {
    const response = await fetch("/config.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`config.json: ${response.status}`);
    config = (await response.json()) as PortalConfig;
  }
  return config;
}

// --- the signed-in session, kept for this browser tab only ---

const SESSION = "claurich.session";

export function currentSession(): Session | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(SESSION) ?? "null") as Session | null;
    return saved && saved.expiresAt > Date.now() + 60_000 ? saved : null;
  } catch {
    return null;
  }
}

function saveSession(email: string, result: { IdToken: string; ExpiresIn: number }): Session {
  const session = { email, idToken: result.IdToken, expiresAt: Date.now() + result.ExpiresIn * 1000 };
  try {
    sessionStorage.setItem(SESSION, JSON.stringify(session));
  } catch {
    // No storage: the session lasts until the page reloads.
  }
  return session;
}

export function signOut() {
  try {
    sessionStorage.removeItem(SESSION);
  } catch {
    // Nothing stored.
  }
  location.hash = "";
  location.reload();
}

// --- Cognito ---

export class CognitoError extends Error {
  constructor(
    readonly type: string,
    message: string,
  ) {
    super(message);
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
async function cognito(operation: string, body: Record<string, unknown>): Promise<any> {
  const { region } = await loadConfig();
  const response = await fetch(`https://cognito-idp.${region}.amazonaws.com/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-amz-json-1.1",
      "X-Amz-Target": `AWSCognitoIdentityProviderService.${operation}`,
    },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const type = String(data.__type ?? "Error").split("#").pop()!;
    throw new CognitoError(type, data.message ?? data.Message ?? `${operation} failed`);
  }
  return data;
}

// What the code screen needs to finish signing in.
export interface Pending {
  email: string;
  kind: "signup" | "signin";
  session?: string;
}

/** Emails a one-time code to the address: a sign-up code if it is new, a sign-in code if not. */
export async function sendCode(rawEmail: string): Promise<Pending> {
  const email = rawEmail.trim().toLowerCase();
  const { userPoolClientId: ClientId } = await loadConfig();
  try {
    const signedUp = await cognito("SignUp", {
      ClientId,
      Username: email,
      UserAttributes: [{ Name: "email", Value: email }],
    });
    return { email, kind: "signup", session: signedUp.Session };
  } catch (err) {
    if (!(err instanceof CognitoError) || err.type !== "UsernameExistsException") throw err;
  }
  try {
    return await startSignIn(email, ClientId);
  } catch (err) {
    // Signed up before but never typed the code: send a fresh sign-up code.
    if (err instanceof CognitoError && err.type === "UserNotConfirmedException") {
      await cognito("ResendConfirmationCode", { ClientId, Username: email });
      return { email, kind: "signup" };
    }
    throw err;
  }
}

async function startSignIn(email: string, ClientId: string): Promise<Pending> {
  let step = await cognito("InitiateAuth", {
    ClientId,
    AuthFlow: "USER_AUTH",
    AuthParameters: { USERNAME: email, PREFERRED_CHALLENGE: "EMAIL_OTP" },
  });
  if (step.ChallengeName === "SELECT_CHALLENGE") {
    step = await cognito("RespondToAuthChallenge", {
      ClientId,
      ChallengeName: "SELECT_CHALLENGE",
      Session: step.Session,
      ChallengeResponses: { USERNAME: email, ANSWER: "EMAIL_OTP" },
    });
  }
  if (step.ChallengeName !== "EMAIL_OTP") throw new Error(`Unexpected sign-in step: ${step.ChallengeName}`);
  return { email, kind: "signin", session: step.Session };
}

/** Finishes signing in with the code from the email. */
export async function confirmCode(pending: Pending, rawCode: string): Promise<Session> {
  const code = rawCode.trim();
  const { userPoolClientId: ClientId } = await loadConfig();
  if (pending.kind === "signup") {
    const confirmed = await cognito("ConfirmSignUp", {
      ClientId,
      Username: pending.email,
      ConfirmationCode: code,
      ...(pending.session ? { Session: pending.session } : {}),
    });
    // The confirmation's session signs the new user straight in, without a second code.
    if (confirmed.Session) {
      const signedIn = await cognito("InitiateAuth", {
        ClientId,
        AuthFlow: "USER_AUTH",
        AuthParameters: { USERNAME: pending.email, PREFERRED_CHALLENGE: "EMAIL_OTP" },
        Session: confirmed.Session,
      });
      if (signedIn.AuthenticationResult) return saveSession(pending.email, signedIn.AuthenticationResult);
    }
    throw new CognitoError("Confirmed", "Your email is confirmed. Send a new code to sign in.");
  }
  const answered = await cognito("RespondToAuthChallenge", {
    ClientId,
    ChallengeName: "EMAIL_OTP",
    Session: pending.session,
    ChallengeResponses: { USERNAME: pending.email, EMAIL_OTP_CODE: code },
  });
  if (!answered.AuthenticationResult) throw new CognitoError("CodeMismatchException", "That code didn't work.");
  return saveSession(pending.email, answered.AuthenticationResult);
}

/** The message a person should see for a failed step. */
export function explain(err: unknown, domain: string): string {
  if (err instanceof CognitoError) {
    switch (err.type) {
      case "UserLambdaValidationException":
        return `Only @${domain} email addresses can use this portal.`;
      case "CodeMismatchException":
        return "That code didn't work. Check the latest email and try again.";
      case "ExpiredCodeException":
      case "NotAuthorizedException":
        return "That code has expired. Send a new one.";
      case "LimitExceededException":
      case "TooManyRequestsException":
        return "Too many attempts. Wait a few minutes and try again.";
      case "Confirmed":
        return err.message;
    }
    return err.message;
  }
  return err instanceof Error ? err.message : String(err);
}
