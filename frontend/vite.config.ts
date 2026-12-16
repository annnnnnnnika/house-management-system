import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"

export default defineConfig({
    plugins: [react()],
    server: { strictPort: true, proxy: { "/v1": "http://127.0.0.1:8000" } },
    build: {
        rollupOptions: {
            output: {
                manualChunks(id) {
                    if (id.includes("/node_modules/")) {
                        if (id.includes("/antd/")) return "antd"
                        if (/\/(react|react-dom|scheduler)\//.test(id)) return "react"
                        if (id.includes("/zod/")) return "validation"
                    }
                },
            },
        },
    },
})
