import prettierRecommended from "eslint-plugin-prettier/recommended"
import tseslint from "typescript-eslint"

export default tseslint.config(
  // The review screen is an independent package with its own ESLint config
  { ignores: ["revue-front/**"] },
  {
    files: ["static/to_compile/**/*.ts"],
    extends: [tseslint.configs.recommended],
    languageOptions: {
      parserOptions: {
        projectService: true,
        tsconfigRootDir: import.meta.dirname,
      },
    },
  },
  {
    // The `test` of e2e_tests/fixtures.ts keeps the BAN stubbed
    files: ["e2e_tests/**/*.spec.ts"],
    languageOptions: { parser: tseslint.parser },
    rules: {
      "no-restricted-imports": [
        "error",
        {
          paths: [
            {
              name: "@playwright/test",
              importNames: ["test"],
              message: "Import `test` from ./fixtures instead.",
            },
          ],
        },
      ],
    },
  },
  prettierRecommended,
)
