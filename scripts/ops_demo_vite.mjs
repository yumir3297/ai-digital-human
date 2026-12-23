import tourist from "../frontend/vite.tourist.config.js";
import admin from "../frontend/vite.admin.config.js";

export default async (env) => {
  const app = process.env.OPS_DEMO_APP;
  const config = await (app === "tourist" ? tourist(env) : admin(env));
  const root = process.env.OPS_DEMO_DIR;
  const target = `http://127.0.0.1:${process.env.OPS_DEMO_API_PORT}`;
  config.envDir = root;
  config.cacheDir = `${process.env.OPS_DEMO_CACHE_DIR}/${app}`;
  config.server.host = "127.0.0.1";
  config.server.port = Number(process.env.OPS_DEMO_SITE_PORT);
  config.server.strictPort = true;
  config.server.proxy = Object.fromEntries(["/api", "/ui-assets", "/health"].map(p => [p, { target }]));
  return config;
};
