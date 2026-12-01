import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";
import { ApiClient } from "./api/client";
import { createAppRouter } from "./app/router";
import { AppProviders, createQueryClient } from "./app/providers";
import "./styles/index.css";

const root = document.getElementById("root");
if (root === null) throw new Error("#root is missing");
createRoot(root).render(
  <AppProviders client={new ApiClient()} queryClient={createQueryClient()}>
    <RouterProvider router={createAppRouter()} />
  </AppProviders>,
);
