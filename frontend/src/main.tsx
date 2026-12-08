import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";
import { createApiClient } from "./modules/authentication/api";
import { createAppRouter } from "./app/router/router";
import { AppProviders, createQueryClient } from "./app/providers/providers";
import "./design-system/index.css";
import { startTheme } from "./design-system/theme";

const root = document.getElementById("root");
if (root === null) throw new Error("#root is missing");
startTheme();
createRoot(root).render(
  <AppProviders client={createApiClient()} queryClient={createQueryClient()}>
    <RouterProvider router={createAppRouter()} />
  </AppProviders>,
);
