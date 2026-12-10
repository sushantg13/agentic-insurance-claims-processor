import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api } from "./api";
import { LOCAL, currentSession } from "./auth";
import { ClaimPage } from "./components/ClaimPage";
import { ClaimsList } from "./components/ClaimsList";
import { Login } from "./components/Login";
import { AssessorHome, Shell } from "./components/Shell";
import { Welcome, chosenView, rememberView, type View } from "./components/Welcome";
import "./styles.css";

// Sign in, then choose a view once, then the pages.
function App() {
  const [email, setEmail] = useState<string | null>(() => currentSession()?.email ?? null);
  const [view, setView] = useState<View | null>(chosenView);

  // Locally there is no sign-in: the local API names the user.
  useEffect(() => {
    if (LOCAL && !email) api.me().then((me) => setEmail(me.email), () => setEmail("local"));
  }, [email]);

  if (!email) return LOCAL ? null : <Login onSignedIn={(session) => setEmail(session.email)} />;

  const choose = (next: View) => {
    rememberView(next);
    setView(next);
    location.hash = "#/";
  };
  if (!view) return <Welcome email={email} onChoose={choose} />;

  return (
    <Shell email={email} view={view} onSwitch={choose}>
      {view === "developer" ? <DeveloperPages /> : <AssessorHome onSwitch={choose} />}
    </Shell>
  );
}

// The developer pages, chosen by the URL hash: #/ is the list, #/claims/<id> one claim.
function DeveloperPages() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const changed = () => {
      setHash(location.hash);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", changed);
    return () => window.removeEventListener("hashchange", changed);
  }, []);
  const claim = hash.match(/^#\/claims\/(.+)$/);
  return claim ? <ClaimPage claimId={decodeURIComponent(claim[1])} /> : <ClaimsList />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
