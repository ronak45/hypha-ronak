// @ts-nocheck
import { NextResponse } from "next/server";
import type { QueryRequest } from "@/lib/types";

export async function POST(req: Request) {
  const body = (await req.json()) as QueryRequest;
  const top_k = body.top_k ?? 12;
  const neighbor_window = body.neighbor_window ?? 1;
  const mode = body.mode ?? "selected";
  const max_docs = body.max_docs ?? 3;

  const params = new URLSearchParams();
  params.set("top_k", String(top_k));
  params.set("neighbor_window", String(neighbor_window));

  const docs = Array.isArray(body.docs) ? body.docs.slice(0, Math.max(0, max_docs)) : [];
  let payload: any = {
    query: body.query,
    top_k,
    neighbor_window,
    mode,
    max_docs,
  };

  if (mode === "selected" && docs.length > 0) {
    // Backend supports both single ticker/year/form and full docs list
    const first = docs[0];
    if (first.ticker) payload.ticker = first.ticker;
    if (first.year) payload.year = first.year;
    if (first.formType) payload.form_type = first.formType;
    payload.docs = docs;
  }

  const url = `http://localhost:8000/query`;

  const r = await fetch(url, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });

  if (!r.ok) {
    const text = await r.text();
    return NextResponse.json({ error: text }, { status: 500 });
  }
  const data = await r.json();
  return NextResponse.json(data);
}


