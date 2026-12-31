// Who writes the tests. One is recommended, so there is nothing to decide, and any other model that can do it is one step away.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Frontier, Preview } from "../api";
import ModelPicker, { useSlash } from "../ModelPicker";
import { Icon, Logo, MistralMark, Spinner } from "../ui";

export const NANO = "mistralai/mistral-5-nano";
const KEY = "observatory.writer";
/** The choice, kept in this browser. Without storage it lasts until the page is closed. */
export const saved = {
  get: () => { try { return localStorage.getItem(KEY) ?? NANO; } catch { return NANO; } },
  set: (model: string) => { try { localStorage.setItem(KEY, model); } catch { /* private window */ } },
};

/** What a draft can cost at the listed price: the code it reads, counted generously, and every token it may write. */
function upTo(m: Frontier, p: Preview): string {
  const n = ((p.characters / 3) * m.input_per_mtok + Number(p.settings.max_tokens) * m.output_per_mtok) / 1e6;
  const at = n < 0.1 ? 1000 : 100; // rounded up, as it is a limit
  return n === 0 ? "Free" : `$${(Math.ceil(n * at) / at).toFixed(n < 0.1 ? 3 : 2)}`;
}

export default function Writer({ models, failed, onRetry, name, value, current, preview, demo, busy, onPick }: {
  models: Frontier[]; failed: boolean; onRetry: () => void; name: string; value: string; current?: Frontier; preview: Preview | null; demo: boolean; busy: boolean; onPick: (model: string) => void;
}) {
  const [changing, setChanging] = useState(false);
  const change = useRef<HTMLButtonElement>(null), wasOpen = useRef(false);
  useEffect(() => { if (wasOpen.current && !changing) change.current?.focus(); wasOpen.current = changing; }, [changing]);
  useSlash(useCallback(() => { if (!busy) setChanging(true); }, [busy]));

  const m = models.find((x) => x.model === value), same = !!current && current.model === value;
  const tags = useMemo<[string, string][]>(() => [[NANO, "Recommended"], ...(current && current.model !== NANO ? [[current.model, "In your code"] as [string, string]] : [])], [current]);
  return (
    <section className="writer" aria-label="Who writes the tests">
      <header>
        {value.startsWith("mistralai/") ? <span className="mis"><MistralMark size={38} /></span> : <Logo name={m?.provider ?? value} size={52} />}
        <div><small>Written by</small><h2>{name}</h2>
          <p>{value === NANO ? "Recommended. It wrote few bad tests in a trial, and costs very little." : same ? "The model your code uses now." : `${m ? `By ${m.provider}. ` : ""}You picked it.`}</p></div>
        {!changing && <button ref={change} className="btn sm" disabled={busy} onClick={() => setChanging(true)}>Change model<kbd>/</kbd></button>}
      </header>
      {changing ? (models.length && preview ? (
        <ModelPicker models={models} value={value} tags={tags} focus onChange={(x) => { onPick(x); setChanging(false); }} onClose={() => setChanging(false)}
          cost={{ head: "10 tests, up to", foot: "Only models that can write a whole set of tests are listed. The price can differ by host.", of: (x) => upTo(x, preview) }} />
      ) : <p className="wait">{failed ? <>The list of models didn't load. <button className="link" onClick={onRetry}><Icon name="refresh" size={14} />Try again</button></> : <><Spinner />Getting the list of models</>}</p>) : (
        <>
          {same && <p className="but"><Icon name="info" size={15} /><span>It's also the model the others are compared with, so its tests may suit itself. Check the right answers closely.</span></p>}
          <dl>
            <div><dt>{m && preview ? `Up to about ${upTo(m, preview)}` : "10 tests"}</dt><dd>{!m || !preview ? "drafted from your code" : demo ? "for 10 tests in a real run" : "for 10 tests"}</dd></div>
            <div><dt>You check every one</dt><dd>before anything runs</dd></div>
            <div><dt>It never grades</dt><dd>Fixed rules do that</dd></div>
          </dl>
        </>
      )}
    </section>
  );
}
