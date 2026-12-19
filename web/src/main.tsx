import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { copyOldStorage } from "./lib/storage";
import "./styles.css";

const client = new QueryClient({
  defaultOptions: {
    queries: {
      // Live updates (WS /live) refresh data; this is a fallback when the
      // socket is down.
      refetchInterval: 60_000,
      staleTime: 10_000,
      retry: 1,
    },
  },
});

// Before the first render, so the trees open as they were under the old name.
copyOldStorage();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={client}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
