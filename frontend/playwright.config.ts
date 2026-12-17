import { defineConfig } from "@playwright/test"

export default defineConfig({
    testDir: "./e2e",
    workers: 1,
    use: {
        baseURL: process.env.HMS_URL ?? "http://localhost:8000",
        launchOptions: { executablePath: process.env.CHROME_BIN },
    },
})
