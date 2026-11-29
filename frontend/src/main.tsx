import { useState } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { applyThemeMode, getStoredTheme } from "./lib/theme";
import "./index.css";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { refetchOnWindowFocus: false, retry: 1, staleTime: 15_000 },
  },
});

function Boot() {
  const [ready] = useState(() => {
    applyThemeMode(getStoredTheme());
    return true;
  });
  return ready ? (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  ) : null;
}

createRoot(document.getElementById("root")!).render(<Boot />);
