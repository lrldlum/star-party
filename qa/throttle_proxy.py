# QA only: TCP proxy that caps throughput (each direction) to simulate ASIAIR Wi-Fi. 127.0.0.1 only.
#   python3 throttle_proxy.py LISTEN_PORT TARGET_PORT MBPS
import asyncio, sys, time
LISTEN, TARGET, RATE = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]) * 1e6
async def pipe(r, w):
    t0, sent = time.monotonic(), 0
    try:
        while data := await r.read(65536):
            sent += len(data)
            ahead = sent / RATE - (time.monotonic() - t0)
            if ahead > 0: await asyncio.sleep(ahead)
            w.write(data); await w.drain()
    except Exception:
        pass
    finally:
        try: w.close()
        except Exception: pass
async def handle(cr, cw):
    sr, sw = await asyncio.open_connection("127.0.0.1", TARGET)
    await asyncio.gather(pipe(cr, sw), pipe(sr, cw))
async def main():
    srv = await asyncio.start_server(handle, "127.0.0.1", LISTEN)
    print(f"throttle 127.0.0.1:{LISTEN} -> :{TARGET} at {RATE/1e6} MB/s", flush=True)
    async with srv: await srv.serve_forever()
asyncio.run(main())
