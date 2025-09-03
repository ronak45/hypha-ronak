// @ts-nocheck
import { NextResponse } from "next/server";

export async function POST(req: Request) {
  const body = await req.json();
  console.log("[DEBUG] Chat API route received request:", body);
  
  const mode = body.mode ?? "selected";
  const max_docs = body.max_docs ?? 3;
  const docs = Array.isArray(body.docs) ? body.docs.slice(0, Math.max(0, max_docs)) : [];

  const payload: any = {
    query: body.query,
    top_k: body.top_k ?? 8,
    neighbor_window: body.neighbor_window ?? 1,
    mode,
    max_docs,
  };

  if (mode === "selected" && docs.length > 0) {
    const first = docs[0] ?? {};
    if (first.ticker) payload.ticker = first.ticker;
    if (first.year) payload.year = first.year;
    if (first.formType) payload.form_type = first.formType;
    // Also forward the full docs array for backend allowed_docs filtering
    payload.docs = docs;
  }

  if (body.conversation_id) {
    payload.conversation_id = body.conversation_id;
  }

  console.log("[DEBUG] Forwarding payload to Python backend:", payload);

  try {
    const r = await fetch("http://localhost:8000/chat", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload),
    });

    const contentType = r.headers.get("content-type") || "";
    let data: any = null;
    let text: string | null = null;

    if (contentType.includes("application/json")) {
      try {
        data = await r.json();
      } catch (e) {
        // Fallback to text if JSON parsing fails
        text = await r.text();
      }
    } else {
      text = await r.text();
    }

    if (!r.ok) {
      const message = (data && (data.detail || data.error)) || text || "Upstream error";
      console.error("[ERROR] Python backend returned error:", { status: r.status, message });
      return NextResponse.json({ error: message, status: r.status }, { status: 500 });
    }

    const payloadOut = data ?? { text };
    console.log("[DEBUG] Python backend response:", payloadOut);
    return NextResponse.json(payloadOut, { status: r.status });
  } catch (err: any) {
    console.error("[ERROR] Failed to reach Python backend:", err?.message || err);
    return NextResponse.json({ error: err?.message || "Failed to reach backend" }, { status: 500 });
  }
}


