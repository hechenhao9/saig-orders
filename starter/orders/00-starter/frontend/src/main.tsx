import { AppShell } from "@saig/ui";
import "@saig/ui/styles.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./app.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AppShell number="00" title="工单助手（模板示例）">
      <App />
    </AppShell>
  </StrictMode>,
);
