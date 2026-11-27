import { useState } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import "./index.css";

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { refetchOnWindowFocus: false, retry: 1, staleTime: 15_000 },
  },
});

function Boot() {
  // 深色主题：跟随本地偏好（用户可在设置里改，存 localStorage）
  const [ready] = useState(() => {
    const saved = localStorage.getItem("iw-theme") || "system";
    const dark =
      saved === "dark" ||
      (saved === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
    document.documentElement.classList.toggle("dark", dark);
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
