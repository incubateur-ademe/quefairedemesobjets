import type { Config } from "jest"

const config: Config = {
  preset: "ts-jest",
  testEnvironment: "jsdom",
  verbose: false,
  setupFiles: ["<rootDir>/static/to_compile/tests/setup_env.ts"],
  transform: {
    "^.+\\.ts?$": "ts-jest",
  },
}

export default config
