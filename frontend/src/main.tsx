import { createRoot } from "react-dom/client";
import "./style.css";

function App() {
  return (
    <main>
      <h1>Caliper</h1>
      <p>Local development API scaffold is ready.</p>
    </main>
  );
}

createRoot(document.getElementById("app")!).render(<App />);
