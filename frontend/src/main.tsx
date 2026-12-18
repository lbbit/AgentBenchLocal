import React from "react"
import ReactDOM from "react-dom/client"

import App from "./App"
import "./index.css"

// 应用入口：挂载根组件（StrictMode 帮助暴露副作用问题）
ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>
)
