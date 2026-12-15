import { invoke } from "@tauri-apps/api/core";
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import "./style.css";

type Mode = "potential" | "either" | "cp" | "flame";
type Report = { running: boolean; error: boolean; lines: string[] };
const emptyReport: Report = { running: false, error: false, lines: [] };
const targetKey = "quanah-cube.targets";
const maxTargetGroups = 5;
const equipmentLevelKey = "quanah-cube.equipment-level";
const equipmentLevels = [140, 150, 160, 200, 250];
const baseCategories = "STR DEX INT LUK ALL ATT MATT HP MP DEF BOSS IED DMG CRIT CRITDMG DROP MESO CD1 CD2".split(" ");

function thresholdOptions(level: number) {
  const main = level >= 160 ? [10, 13] : [9, 12];
  const all = level >= 160 ? [7, 10] : [6, 9];
  return ["STR", "DEX", "INT", "LUK", "ALL"].flatMap(stat =>
    (stat === "ALL" ? all : main).map(minimum => [`${stat}${minimum}`, `${stat} ≥${minimum}%`])
  );
}

const thresholdCodes = [...thresholdOptions(150), ...thresholdOptions(160)].map(([code]) => code);
const customStatPattern = /^(STR|DEX|INT|LUK)>\d{1,3}(?:\.\d)?$/;
const categoryLabels: Record<string, string> = {
  ...Object.fromEntries([...thresholdOptions(150), ...thresholdOptions(160)]),
  ATT: "ATT %", MATT: "MATT %", CD1: "CDR -1 秒", CD2: "CDR -2 秒",
};
const cpKey = "quanah-cube.stop-on-cp";
const detailedLogKey = "quanah-cube.detailed-log";
const alertVolumeKey = "quanah-cube.alert-volume-v2";

function selectedCategories(target: string) {
  const codes = target.split("|").flatMap(part => {
    const code = part.trim().toUpperCase();
    return code === "CD" ? ["CD1", "CD2"] : [code];
  });
  return [...new Set(codes)]
    .filter(part => baseCategories.includes(part) || thresholdCodes.includes(part) || customStatPattern.test(part));
}

function isTargetGroup(value: unknown): value is string[] {
  return Array.isArray(value) && value.length === 3 && value.every(item => typeof item === "string");
}

function loadTargets(): string[][] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem(targetKey) ?? "null");
    const groups = isTargetGroup(saved) ? [saved] : saved;
    if (Array.isArray(groups) && groups.length >= 1 && groups.length <= maxTargetGroups && groups.every(isTargetGroup)) {
      return groups.map(group => group.map(value => selectedCategories(value).join("|")));
    }
  } catch {
    // Invalid stored preferences fall back to the example.
  }
  return [["STR", "STR|ALL", ""]];
}

function App() {
  const [equipmentLevel, setEquipmentLevel] = useState(() => {
    const saved = Number(localStorage.getItem(equipmentLevelKey));
    return equipmentLevels.includes(saved) ? saved : 160;
  });
  const [targets, setTargets] = useState(loadTargets);
  const [stopOnCp, setStopOnCp] = useState(() => localStorage.getItem(cpKey) === "true");
  const [detailedLog, setDetailedLog] = useState(() => localStorage.getItem(detailedLogKey) === "true");
  const [maxRolls, setMaxRolls] = useState("99999");
  const [alertVolume, setAlertVolume] = useState(() => {
    const saved = localStorage.getItem(alertVolumeKey);
    const volume = saved === null
      ? Math.round(Number(localStorage.getItem("quanah-cube.alert-volume") ?? "100") / 2)
      : Number(saved);
    return Number.isInteger(volume) && volume >= 0 && volume <= 100 ? volume : 50;
  });
  const [report, setReport] = useState(emptyReport);
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  const [customTarget, setCustomTarget] = useState<{ group: number; slot: number } | null>(null);
  const [customStat, setCustomStat] = useState("STR");
  const [customMinimum, setCustomMinimum] = useState("33");
  const [updateVersion, setUpdateVersion] = useState("");
  const [updateStatus, setUpdateStatus] = useState("");
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const log = useRef<HTMLPreElement>(null);
  const busy = pending || report.running;

  async function checkUpdate(manual = false) {
    setCheckingUpdate(true);
    setUpdateStatus("");
    try {
      const version = await invoke<string>("check_update");
      setUpdateVersion(version);
      if (manual && !version) setUpdateStatus("暂无新版");
    } catch (error) {
      if (manual) setUpdateStatus(`检查更新失败：${String(error)}`);
    } finally {
      setCheckingUpdate(false);
    }
  }

  useEffect(() => { void checkUpdate(); }, []);

  async function installUpdate() {
    setPending(true);
    setUpdateStatus("正在下载并校验更新…");
    try {
      await invoke("install_update", { version: updateVersion });
    } catch (error) {
      setUpdateStatus(`更新失败：${String(error)}`);
      setPending(false);
    }
  }
  const hasTargets = targets.some(group => group.some(Boolean));
  const categories = [...baseCategories, ...thresholdOptions(equipmentLevel).map(([code]) => code)];

  useEffect(() => {
    if (!report.running) return;
    let active = true;
    let timer: number;
    const poll = async () => {
      try {
        const next = await invoke<Report>("get_report");
        if (!active) return;
        setReport(next);
        if (next.running) timer = window.setTimeout(poll, 250);
      } catch (error) {
        if (active) {
          setMessage(String(error));
          timer = window.setTimeout(poll, 1000);
        }
      }
    };
    timer = window.setTimeout(poll, 250);
    return () => { active = false; window.clearTimeout(timer); };
  }, [report.running]);

  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [report.lines]);

  function saveTargets(next: string[][]) {
    setTargets(next);
    localStorage.setItem(targetKey, JSON.stringify(next));
  }

  function updateTarget(groupIndex: number, index: number, value: string) {
    saveTargets(targets.map((group, position) => position === groupIndex
      ? group.map((target, slot) => slot === index ? value : target)
      : group));
  }

  function changeEquipmentLevel(level: number) {
    const nextOptions = thresholdOptions(level);
    const replacements = new Map(thresholdOptions(equipmentLevel).map(([code], index) =>
      [code, nextOptions[index][0]]
    ));
    setEquipmentLevel(level);
    localStorage.setItem(equipmentLevelKey, String(level));
    saveTargets(targets.map(group => group.map(target =>
      [...new Set(selectedCategories(target).map(code => replacements.get(code) ?? code))].join("|")
    )));
  }

  async function start(nextMode: Mode) {
    const limit = Number(maxRolls);
    if (!/^\d+$/.test(maxRolls) || !Number.isSafeInteger(limit) || limit < 1 || limit > 4294967295) {
      setMessage("请输入有效的重洗次数上限（1–4294967295）。");
      return;
    }
    const normalized = targets.map(group => group.map(target => target || "*"));
    setPending(true);
    setMessage("");
    try {
      await invoke("start_run", {
        mode: nextMode, targets: normalized, detailedLog, alertVolume, maxRolls: limit,
      });
      setReport({ running: true, error: false, lines: [] });
    } catch (error) {
      setMessage(String(error));
    } finally {
      setPending(false);
    }
  }

  function startReroll() {
    if (targets.length > 1 && targets.some(group => !group.some(Boolean))) {
      setMessage("每组至少选一条目标词条。");
      return;
    }
    if (!hasTargets && !stopOnCp) {
      setMessage("请选择至少一个目标词条，或勾选 CP 增加时停止。");
      return;
    }
    void start(hasTargets ? (stopOnCp ? "either" : "potential") : "cp");
  }

  async function stop() {
    setPending(true);
    try {
      await invoke("stop_run");
    } catch (error) {
      setMessage(String(error));
    } finally {
      setPending(false);
    }
  }

  const countdown = report.running ? report.lines.at(-1)?.match(/^切回游戏倒计时 (\d)$/)?.[1] : undefined;
  const outputLines = report.lines.filter(line => !line.startsWith("切回游戏倒计时 "));
  const status = report.running ? "正在运行" :
    report.error ? "运行异常" : report.lines.length ? "已结束" : "待机";

  return (
    <main>
      <header className="page-header">
        <div className="mark" aria-hidden="true">Q</div>
        <div><h1>Quanah Cube</h1><p>潜能词条与战斗力</p></div>
        <span className="status" data-active={report.running} role="status">{status}</span>
      </header>
        <section className="panel" aria-labelledby="targets-heading">
          <h2 id="targets-heading">目标词条</h2>
          <p>三条可换序。每条可选多个备选，留空表示任意。冷却缩减按总秒数计算。</p>
          <p>主属性百分比按总和判断，全属性计入主属性时按 1.15 倍折算。</p>
          <label className="cp-toggle">
            装备等级
            <select value={equipmentLevel} disabled={busy}
              onChange={event => changeEquipmentLevel(Number(event.target.value))}>
              {equipmentLevels.map(level => <option key={level} value={level}>{level}</option>)}
            </select>
          </label>
          {targets.map((group, groupIndex) => (
            <div className="target-group" key={groupIndex}>
              {targets.length > 1 && (
                <div className="target-group-heading">
                  <h3>{groupIndex === 0 ? "目标组 1" : `或 · 目标组 ${groupIndex + 1}`}</h3>
                  <button type="button" disabled={busy} aria-label={`移除目标组 ${groupIndex + 1}`}
                    onClick={() => {
                      setCustomTarget(null);
                      saveTargets(targets.filter((_, index) => index !== groupIndex));
                    }}>移除</button>
                </div>
              )}
              <div className="target-list">
                {group.map((target, index) => {
                  const selected = selectedCategories(target);
                  const available = categories.filter(category => !selected.includes(category));
                  return <div className="target-row" key={index}>
                    <span>条件 {index + 1}</span>
                    <div className="target-controls">
                      {selected.map(category => (
                        <button type="button" className="chip" disabled={busy} key={category}
                          aria-label={`移除目标组 ${groupIndex + 1} 条件 ${index + 1} 的 ${category}`}
                          onClick={() => updateTarget(groupIndex, index, selected.filter(value => value !== category).join("|"))}>
                          {categoryLabels[category] ?? (customStatPattern.test(category)
                            ? `${category.replace(">", " 总和 > ")}%` : category)} <span aria-hidden="true">×</span>
                        </button>
                      ))}
                      <select aria-label={`给目标组 ${groupIndex + 1} 条件 ${index + 1} 添加词条`} value="" disabled={busy}
                        onChange={event => {
                          if (event.target.value === "custom") setCustomTarget({ group: groupIndex, slot: index });
                          else if (event.target.value) updateTarget(groupIndex, index, [...selected, event.target.value].join("|"));
                        }}>
                        <option value="" disabled>{selected.length ? "添加备选" : "任意 · 选择词条"}</option>
                        {available.map(category => <option key={category} value={category}>{categoryLabels[category] ?? category}</option>)}
                        <option value="custom">自定义主属性总和…</option>
                      </select>
                      {customTarget?.group === groupIndex && customTarget.slot === index && <>
                        <select aria-label="主属性" value={customStat} disabled={busy}
                          onChange={event => setCustomStat(event.target.value)}>
                          {["STR", "DEX", "INT", "LUK"].map(stat => <option key={stat}>{stat}</option>)}
                        </select>
                        <label>总和 &gt; <input aria-label="主属性总和门槛" type="number" min="0" max="999.9"
                          step="0.1" value={customMinimum} disabled={busy}
                          onChange={event => setCustomMinimum(event.target.value)} />%</label>
                        <button type="button" disabled={busy || !customStatPattern.test(`${customStat}>${customMinimum}`)}
                          onClick={() => {
                            updateTarget(groupIndex, index,
                              [...new Set([...selected, `${customStat}>${Number(customMinimum)}`])].join("|"));
                            setCustomTarget(null);
                          }}>添加</button>
                        <button type="button" onClick={() => setCustomTarget(null)}>取消</button>
                      </>}
                    </div>
                  </div>;
                })}
              </div>
            </div>
          ))}
          <button className="group-toggle" type="button" disabled={busy || targets.length >= maxTargetGroups}
            onClick={() => saveTargets([...targets, ["", "", ""]])}>
            添加目标组（{targets.length}/{maxTargetGroups}）
          </button>
          <label className="cp-toggle">
            <input type="checkbox" checked={stopOnCp} disabled={busy}
              onChange={event => {
                setStopOnCp(event.target.checked);
                localStorage.setItem(cpKey, String(event.target.checked));
              }} />
            <span>CP 增加时停止</span>
          </label>
        </section>
      <section className="panel result" aria-labelledby="result-heading">
        <div className="result-heading"><h2 id="result-heading">读取结果</h2>
          {countdown
            ? <span className="countdown" role="status">切回游戏 · {countdown} 秒</span>
            : <span>先打开魔方结果页，再在 5 秒内切回游戏</span>}
        </div>
        <label className="cp-toggle">
          提示音量
          <input type="range" min={0} max={100} value={alertVolume} disabled={busy}
            onChange={event => {
              const volume = Number(event.target.value);
              setAlertVolume(volume);
              localStorage.setItem(alertVolumeKey, String(volume));
            }} />
          <span>{alertVolume}%</span>
        </label>
        <label className="cp-toggle">
          每次启动的重洗上限
          <input type="number" min={1} max={4294967295} step={1} value={maxRolls} disabled={busy}
            onChange={event => setMaxRolls(event.target.value)} />
          <span>次</span>
        </label>
        <label className="cp-toggle">
          <input type="checkbox" checked={detailedLog} disabled={busy}
            onChange={event => {
              setDetailedLog(event.target.checked);
              localStorage.setItem(detailedLogKey, String(event.target.checked));
            }} />
          <span>详细日志</span>
        </label>
        <pre ref={log} tabIndex={0} aria-label="运行输出">{outputLines.join("\n") || "重洗结束后，这里会显示结果。"}</pre>
        {message && <p className="error" role="alert">{message}</p>}
        <div className="cp-toggle">
          <button type="button" disabled={busy || checkingUpdate} onClick={() => void checkUpdate(true)}>
            {checkingUpdate ? "正在检查…" : "检查更新"}
          </button>
          {updateVersion && <button type="button" disabled={busy || checkingUpdate} onClick={() => void installUpdate()}>
            更新到 {updateVersion} 并重启
          </button>}
          {updateStatus && <span role="status">{updateStatus}</span>}
        </div>
      </section>
      <footer>
        {!report.running && <button disabled={busy} onClick={() => void start("flame")}>开始 Auto Flame</button>}
        <div className="spacer" />
        {report.running
          ? <button className="stop" disabled={pending} onClick={() => void stop()}>停止</button>
          : <button className="start" disabled={busy} onClick={startReroll}>开始重洗</button>}
      </footer>
    </main>
  );
}

createRoot(document.getElementById("app")!).render(<App />);
