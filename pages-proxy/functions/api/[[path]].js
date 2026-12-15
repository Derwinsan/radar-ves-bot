export async function onRequest(context) {
  if (!context.env.RADAR_WORKER) {
    return new Response(JSON.stringify({ ok: false, error: "Falta vincular RADAR_WORKER en Settings -> Bindings" }), {
      status: 500,
      headers: { "Content-Type": "application/json" }
    });
  }
  return context.env.RADAR_WORKER.fetch(context.request);
}