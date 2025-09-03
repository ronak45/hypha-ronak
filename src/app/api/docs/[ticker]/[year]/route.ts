import { getFiling } from "@/lib/filings";
import { NextResponse } from "next/server";

export async function GET(
    request: Request,
    { params }: { params: Promise<{ ticker: string, year: string }> }
) {
    const { ticker, year } = await params;
    const filing = await getFiling(ticker, year);
    return NextResponse.json({ filing });
}