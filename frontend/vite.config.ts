import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// contracts/ frontend'in dışında: karar eşikleri ve demo profili orada tek kaynakta
// duruyor (bkz. contracts/decision-rules.json). Vite'ın varsayılan dosya kapsamı
// proje kökü olduğu için hem takma ad hem de fs izni gerekiyor.
const contractsDir = fileURLToPath(new URL('../contracts', import.meta.url))

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { '@contracts': contractsDir },
  },
  server: {
    fs: { allow: ['.', contractsDir] },
  },
})
