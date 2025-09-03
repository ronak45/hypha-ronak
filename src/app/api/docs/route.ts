import { NextResponse } from "next/server";
import { listFilings } from "@/lib/filings";

export async function GET(): Promise<NextResponse<{ filings: Record<string, string[]> }>> {
    const filings = await listFilings();
    return NextResponse.json({ filings });
}