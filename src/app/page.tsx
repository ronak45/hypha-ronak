"use client";
import { useEffect, useMemo, useState } from "react";
import type { DocSelection, QueryScopeMode } from "@/lib/types";
import ChatInterface from "./components/ChatInterface";

type FilingMap = Record<string, string[]>;

export default function Home() {
  const [companies, setCompanies] = useState<FilingMap>({});
  const [flatDocs, setFlatDocs] = useState<{ticker:string; year:number; formType:string; title:string}[]>([]);
  const [search, setSearch] = useState("");
  const [year, setYear] = useState<string>("");
  const [docs, setDocs] = useState<DocSelection[]>([]);
  const [mode, setMode] = useState<QueryScopeMode>("all");

  useEffect(() => {
    (async () => {
      const r = await fetch("/api/docs");
      const data = (await r.json()) as { filings: FilingMap, flat: {ticker:string; year:number; formType:string; title:string}[] };
      setCompanies(data.filings);
      setFlatDocs(data.flat);
    })();
  }, []);

  // If scope switches to all, clear selected docs
  useEffect(() => {
    if (mode === "all" && docs.length > 0) {
      setDocs([]);
    }
  }, [mode]);

  const filteredTickers = useMemo(() => {
    const s = search.trim().toUpperCase();
    if (!s) return Object.keys(companies);
    return Object.keys(companies).filter(k => k.includes(s));
  }, [companies, search]);

  const addDoc = () => {
    if (!search || !year) return;
    setDocs(prev => [{ ticker: search.toUpperCase(), year: Number(year), formType: "10-K" }, ...prev]);
    setSearch("");
    setYear("");
  };

  const removeDoc = (idx: number) => setDocs(prev => prev.filter((_, i) => i !== idx));

  const handleNewConversation = () => {
    // This can be used to reset any additional state if needed
  };

  return (
    <main className="px-8 py-10 max-w-7xl mx-auto space-y-8 bg-white">
      <section className="border rounded-xl p-6 shadow-sm bg-white">
        <h2 className="font-semibold mb-3">Limit context to below documents</h2>
        <div className="flex items-center gap-2 mb-4">
          <label className="text-sm">Scope</label>
          <select className="w-40 border rounded-md p-3" value={mode} onChange={e => setMode(e.target.value as QueryScopeMode)}>
            <option value="all">All documents</option>
            <option value="selected">Filtered: selected docs</option>
          </select>
        </div>
        {mode === "selected" && (
          <>
            <div className="flex flex-wrap items-center gap-2 mb-4">
              <select className="w-40 border rounded-md p-3" value={search} onChange={e => setSearch(e.target.value)}>
                <option value="">Select Ticker</option>
                {[...new Set(flatDocs.map(d => d.ticker))].map(t => (
                  <option key={t} value={t}>{t}</option>
                ))}
              </select>
              <select className="w-32 border rounded-md p-3" value={year} onChange={e => setYear(e.target.value)}>
                <option value="">Select Year</option>
                {[...new Set(flatDocs.filter(d => !search || d.ticker===search).map(d => d.year))]
                  .sort((a,b)=>b-a)
                  .map(y => <option key={y} value={y}>{y}</option>)}
              </select>
              <select className="w-32 border rounded-md p-3" value={""} onChange={()=>{}}>
                <option value="">Form Type</option>
                <option value="10-K">Form 10K</option>
              </select>
              <button className="bg-indigo-600 text-white px-4 py-2 rounded-md" onClick={addDoc}>Add</button>
            </div>
            <ul className="space-y-3">
              {docs.map((d, i) => (
                <li key={`${d.ticker}-${d.year}-${i}`} className="flex items-center justify-between border rounded-md p-3 bg-white">
                  <span>{d.ticker} — {d.year} · Form 10K</span>
                  <button className="text-red-600" onClick={() => removeDoc(i)}>✕</button>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>

      <section className="grid grid-cols-12 gap-6">
        <div className="col-span-8 border rounded-xl shadow-sm bg-white" style={{ height: "70vh" }}>
          <ChatInterface 
            docs={docs} 
            mode={mode} 
            onNewConversation={handleNewConversation}
          />
        </div>
        <div className="col-span-4 border rounded-xl p-4 shadow-sm bg-white">
          <div className="mb-4">
            <h3 className="font-semibold text-gray-900 mb-2">Document Preview</h3>
            <p className="text-sm text-gray-600">
              Select a document to preview its content while chatting.
            </p>
          </div>
          <div className="space-y-3">
            {flatDocs.slice(0, 10).map((doc, idx) => (
              <div key={`${doc.ticker}-${doc.year}-${idx}`} className="p-3 border rounded-md hover:bg-gray-50 cursor-pointer">
                <div className="font-medium text-sm">{doc.ticker}</div>
                <div className="text-xs text-gray-500">{doc.year} · {doc.formType}</div>
              </div>
            ))}
          </div>
        </div>
      </section>
    </main>
  );
}