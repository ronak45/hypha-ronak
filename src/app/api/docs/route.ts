import { NextResponse } from "next/server";
import { listFilings, listAllDocsFlat } from "@/lib/filings";

export async function GET(): Promise<NextResponse<{ filings: Record<string, string[]>; flat: { ticker: string; year: number; formType: string; title: string }[] }>> {
    const filings = await listFilings();
    const flat = await listAllDocsFlat();
    return NextResponse.json({ filings, flat });
}