import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { createReadStream, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { defineConfig, type Plugin } from "vite";

function localOcrAssets(): Plugin {
  const resolve = createRequire(import.meta.url).resolve;
  const assets = new Map([
    ["worker.min.js", resolve("tesseract.js/dist/worker.min.js")],
    ["worker.min.js.LICENSE.txt", resolve("tesseract.js/dist/worker.min.js.LICENSE.txt")],
    ["tesseract-js-license.txt", resolve("tesseract.js/LICENSE.md")],
    ["tesseract-core-license.txt", resolve("tesseract.js-core/LICENSE")],
    ["tesseract-core-lstm.wasm.js", resolve("tesseract.js-core/tesseract-core-lstm.wasm.js")],
    ...["eng", "hin", "tel", "mar", "tam", "guj", "kan", "ori", "ben"].map(language => [
      `${language}.traineddata.gz`, resolve(`@tesseract.js-data/${language}/4.0.0_best_int/${language}.traineddata.gz`),
    ] as const),
  ]);

  return {
    name: "yuktiflow-ocr-assets",
    configureServer(server) {
      server.middlewares.use("/ocr", (request, response, next) => {
        const name = request.url?.split("?")[0].slice(1) ?? "";
        const path = assets.get(name);
        if (!path) return next();
        response.setHeader("Content-Type", name.endsWith(".js") ? "application/javascript" : "application/octet-stream");
        const file = createReadStream(path);
        file.on("error", next);
        file.pipe(response);
      });
    },
    generateBundle() {
      for (const [name, path] of assets) {
        this.emitFile({type: "asset", fileName: `ocr/${name}`, source: readFileSync(path)});
      }
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), localOcrAssets()],
  server: { proxy: { "/pg-preview": { target: "http://127.0.0.1:8001", rewrite: path => path.replace(/^\/pg-preview/, "") } } },
});
