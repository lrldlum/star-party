// QA only: lets the web build talk SMB to the docker ASIAIR simulator. Browsers have no TCP sockets,
// so transport.web.ts opens ws://127.0.0.1:<port>/?host=H&port=P and this pipes bytes to H:P.
// Listens on 127.0.0.1 only and only forwards to SMB_ALLOW (default 127.0.0.1:1445, the simulator).
//   node tools/smb-ws-bridge.mjs 18790   (8790 is taken on the box)
import net from "node:net";
import { WebSocketServer } from "ws";

const port = Number(process.argv[2] ?? 18790);
const allow = new Set((process.env.SMB_ALLOW ?? "127.0.0.1:1445").split(","));
const wss = new WebSocketServer({ host: "127.0.0.1", port });
wss.on("connection", (ws, req) => {
  const q = new URL(req.url ?? "/", "http://x").searchParams;
  const target = `${q.get("host")}:${q.get("port")}`;
  if (!allow.has(target)) {
    ws.send(`error:not allowed: ${target}`);
    ws.close();
    return;
  }
  const sock = net.connect(Number(q.get("port")), q.get("host"), () => ws.send("open"));
  sock.on("data", (b) => ws.send(b));
  sock.on("error", (e) => { try { ws.send(`error:${e.message}`); } catch {} ws.close(); });
  sock.on("close", () => ws.close());
  ws.on("message", (m) => sock.write(Buffer.isBuffer(m) ? m : Buffer.from(m)));
  ws.on("close", () => sock.destroy());
});
console.log(`smb-ws-bridge on ws://127.0.0.1:${port} -> ${[...allow].join(", ")}`);
