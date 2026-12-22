import { fileURLToPath } from "node:url";

export const frontendRoot = fileURLToPath(new URL(".", import.meta.url));

export function makeAppConfig({ app, port }) {
  return {
    root: `${frontendRoot}/apps/${app}`,
    cacheDir: `${frontendRoot}/node_modules/.vite/${app}`,
    envDir: frontendRoot,
    publicDir: `${frontendRoot}/.public-${app}`,
    server: {
      host: "0.0.0.0",
      port,
      strictPort: true,
      fs: { allow: [frontendRoot] },
      proxy: {
        "/api": {
          target: "http://127.0.0.1:8000",
          changeOrigin: false,
        },
        "/ui-assets": { target: "http://127.0.0.1:8000", changeOrigin: true },
      },
    },
    preview: { host: "0.0.0.0", port: port + 1000, strictPort: true },
    build: {
      outDir: `${frontendRoot}/dist/${app}`,
      // Each app owns a separate outDir, so clear only its stale hashed assets on rebuild.
      emptyOutDir: true,
      manifest: process.env.PUBLIC_BUILD_MODE === "internal" ? "internal-manifest.json" : true,
      rollupOptions: {
        input: `${frontendRoot}/apps/${app}/index.html`,
        output: {
          sourcemap: false,
          plugins: [{
            name: "release-module-inventory",
            generateBundle(_options, bundle) {
              const chunks = Object.values(bundle).filter((item) => item.type === "chunk");
              const frontendPrefix = frontendRoot.replaceAll("\\", "/").replace(/\/$/, "");
              const normalizePath = (normalized) => {
                if (normalized === frontendPrefix) return "<frontend>";
                if (normalized.startsWith(`${frontendPrefix}/node_modules/`)) {
                  return `node_modules/${normalized.slice(`${frontendPrefix}/node_modules/`.length)}`;
                }
                if (normalized.startsWith(`${frontendPrefix}/`)) {
                  return `<frontend>/${normalized.slice(frontendPrefix.length + 1)}`;
                }
                const marker = "/node_modules/";
                const index = normalized.lastIndexOf(marker);
                if (index >= 0) return `node_modules/${normalized.slice(index + marker.length)}`;
                if (normalized.startsWith("node_modules/")) return normalized;
                if (normalized.startsWith("/") || /^[A-Za-z]:\//.test(normalized)) {
                  return `<external>/${normalized.split("/").filter(Boolean).pop()}`;
                }
                return normalized;
              };
              const normalizeSource = (source) => {
                const normalized = source.replaceAll("\\", "/");
                if (normalized.startsWith("\0")) {
                  const inner = normalized.slice(1);
                  if (inner.startsWith("/") || /^[A-Za-z]:\//.test(inner)) {
                    return `virtual:${normalizePath(inner)}`;
                  }
                  return `virtual:${inner}`;
                }
                return normalizePath(normalized);
              };
              this.emitFile({
                type: "asset",
                fileName: ".vite/module-inventory.json",
                source: JSON.stringify({ format: 1, chunks: chunks.map(({ fileName, modules }) => ({
                  file: fileName,
                  modules: Object.entries(modules)
                    .filter(([, info]) => info && info.renderedLength > 0)
                    .map(([source]) => normalizeSource(source))
                    .sort(),
                })) }, null, 2) + "\n",
              });
            },
          }],
        },
      },
    },
  };
}
