import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// contracts/ frontend'in dışında: karar eşikleri ve demo profili orada tek
// kaynakta duruyor (contracts/decision-rules.json). Vite'ın varsayılan dosya
// kapsamı proje kökü olduğu için hem takma ad hem fs izni gerekiyor.
const contractsDir = fileURLToPath(new URL("../contracts", import.meta.url));

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { "@contracts": contractsDir },
  },
  server: {
    // Aynı ağdaki telefon/bilgisayarlardan erişilebilsin.
    host: true,
    fs: { allow: [".", contractsDir] },
    // API istekleri aynı origin'e gider; dev sunucusu bunları backend'e iletir.
    proxy: {
      "/api": { target: "http://127.0.0.1:8000", changeOrigin: true },
      "/health": { target: "http://127.0.0.1:8000", changeOrigin: true },
    },
  },
});
