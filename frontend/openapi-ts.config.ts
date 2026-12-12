import { defineConfig } from "@hey-api/openapi-ts";

// Types only: the API client is written by hand (src/api/).
export default defineConfig({
  input: "openapi.json",
  output: "src/api/generated",
  plugins: ["@hey-api/typescript"],
});
