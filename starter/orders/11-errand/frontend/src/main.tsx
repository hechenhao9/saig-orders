import { AppShell } from "@saig/ui";
import "@saig/ui/styles.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./app.css";

// 演示台里的每一格是一台“手机”：去掉标题栏，只留手机内容
if (window.location.hash.includes("embed=1")) document.documentElement.classList.add("embed");

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AppShell>
      <App />
    </AppShell>
  </StrictMode>,
);
