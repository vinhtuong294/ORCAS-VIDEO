import React from "react";
import { createRoot } from "react-dom/client";
import "@daypicker/react/style.css";
import App from "./App";
import "./styles/index.css";
import "./styles/table.css";

createRoot(document.getElementById("root")).render(<App />);
