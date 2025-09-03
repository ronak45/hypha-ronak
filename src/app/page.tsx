"use client";
import { useState } from "react";

export default function Home() {
  const [prompt, setPrompt] = useState("");

  const ask = async () => alert(`Asking: ${prompt}`);

  return (
    <main className="p-8 max-w-2xl mx-auto">
      <h1 className="text-2xl font-bold mb-4">Equity Research Chatbot</h1>
      <div className="flex flex-row gap-2 items-center">
        <textarea
          className="w-full border rounded p-2"
          rows={1}
          value={prompt}
          onChange={e => setPrompt(e.target.value)}
        />
        <button className="bg-blue-600 text-white px-4 py-2 rounded hover:cursor-pointer" onClick={ask}>
          Ask
        </button>
      </div>
    </main>
  );
}