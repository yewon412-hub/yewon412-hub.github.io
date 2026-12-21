// 데일리·위클리·먼슬리 페이지 공통 함수
async function getText(path) {
  const r = await fetch(path + "?t=" + Date.now(), { cache: "no-store" });
  if (!r.ok) throw new Error(path + " 읽기 실패");
  return await r.text();
}

async function getCsv(path) {
  const lines = (await getText(path)).trim().split(/\r?\n/);
  const head = lines[0].split(",");
  return lines.slice(1).map(l => {
    const v = l.split(",");
    const o = {};
    head.forEach((h, i) => (o[h] = v[i]));
    return o;
  });
}

// 복사 버튼: 지정한 <pre>의 글자를 그대로 복사
function addCopy(btn, pre) {
  btn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(pre.textContent);
      btn.textContent = "복사됨";
    } catch (e) {
      const r = document.createRange();
      r.selectNodeContents(pre);
      const s = getSelection();
      s.removeAllRanges();
      s.addRange(r);
      document.execCommand("copy");
      btn.textContent = "복사됨";
    }
    setTimeout(() => (btn.textContent = "복사"), 1500);
  });
}

// 반올림(half-up)
function r1(x) { return (Math.round(Math.abs(x) * 10 + 1e-9) / 10) * Math.sign(x); }
function pct(a, b) {
  if (!b) return null;
  return r1((a / b - 1) * 100);
}
function sgn(p) {
  if (p === null || isNaN(p)) return "-";
  return (p > 0 ? "+" : p < 0 ? "-" : "") + Math.abs(p).toFixed(1) + "%";
}
function comma(n, d = 0) {
  return Number(n).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
}

// 관세청 10일 단위 잠정치 → 사용자 수출입 양식
const ITEMS = ["반도체","철강제품","승용차","석유제품","무선통신기기","선박","자동차부품","컴퓨터주변기기","정밀기기","가전제품"];

function slot(r) { return r["기간"].startsWith("01~1") ? 0 : r["기간"] === "01~20" ? 1 : 2; }
function key(r) { return r["월"] + "-" + slot(r); }
function prevMonth(ym, back) {
  let y = +ym.slice(0, 4), m = +ym.slice(4) - back;
  while (m <= 0) { m += 12; y -= 1; }
  return y + String(m).padStart(2, "0");
}
function bn(v) { return "$" + (v / 1e6).toFixed(2) + "bn"; }

function exportText(idx, r) {
  const yo = idx[prevMonth(r["월"], 12) + "-" + slot(r)];
  const mo = idx[prevMonth(r["월"], 1) + "-" + slot(r)];
  const p = (name, base) => (base ? sgn(pct(+r[name], +base[name])) : "-");
  const m = +r["월"].slice(4), n = +r["기간"].split("~")[1];
  const lines = [];
  lines.push(`한국 ${m}월 1~${n}일 품목별 수출`, "");
  lines.push(`▶️ 전체 수출: ${bn(+r["전체"])} (${p("전체", yo)} YoY, ${p("전체", mo)} MoM)`, "");
  lines.push("[주요 품목별 수출]");
  [...ITEMS].sort((a, b) => +r[b] - +r[a]).forEach((name, i) => {
    lines.push(i === 0
      ? `▪️ ${name}: ${bn(+r[name])} (${p(name, yo)} YoY, ${p(name, mo)} MoM)`
      : `▪️ ${name}: ${bn(+r[name])} (${p(name, yo)}, ${p(name, mo)})`);
  });
  lines.push("", "자료: 관세청 / 단위: 백만달러 환산");
  return lines.join("\n");
}

