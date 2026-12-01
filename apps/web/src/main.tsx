import { createRoot } from "react-dom/client";
import { App } from "./App";
import { ApiClient } from "./api/client";

createRoot(document.getElementById("root")!).render(<App client={new ApiClient()} />);
