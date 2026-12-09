import { StrictMode, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { ClaimPage } from "./components/ClaimPage";
import { ClaimsList } from "./components/ClaimsList";
import "./styles.css";

// Two pages, chosen by the URL hash: #/ is the list, #/claims/<id> one claim.
function App() {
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
