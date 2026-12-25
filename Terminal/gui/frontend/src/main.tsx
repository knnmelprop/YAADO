import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { CrashGuard } from "./components/CrashGuard";
import "./fonts.css";
import "./styles.css";
import { applyTheme } from "./theme";

applyTheme();
// The server has stored the token in a cookie; keep it out of the address and the history.
if (window.location.search) window.history.replaceState(null, "", window.location.pathname + window.location.hash);

const client = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: true, staleTime: 2000 } },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <CrashGuard>
        <App />
      </CrashGuard>
    </QueryClientProvider>
  </StrictMode>,
);
