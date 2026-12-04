import { useState } from "react";

const protocols = {
  chat: ["OpenAI Chat Completions（兼容接口）", "https://api.openai.com/v1"],
  responses: ["OpenAI Responses", "https://api.openai.com/v1"],
  anthropic: ["Anthropic Messages", "https://api.anthropic.com/v1"],
  gemini: ["Google Gemini generateContent", "https://generativelanguage.googleapis.com/v1beta"],
  ollama: ["Ollama 原生接口", "http://127.0.0.1:11434"],
} as const;
type Protocol = keyof typeof protocols;
const tasks = { classify: "分类", translate: "翻译", summarize: "摘要", score: "评分", brief: "简报" };
type Task = keyof typeof tasks;
type Models = Record<Task, string>;
export type Connection = { default_model?: string; protocol: Protocol; base_url: string; models: Models; json_mode: string };
const taskKeys = Object.keys(tasks) as Task[];

const keyNames: Record<string, string> = {
  "https://api.openai.com/v1": "OPENAI_API_KEY",
  "https://api.anthropic.com/v1": "ANTHROPIC_API_KEY",
  "https://generativelanguage.googleapis.com/v1beta": "GEMINI_API_KEY",
  "https://api.deepseek.com": "DEEPSEEK_API_KEY",
  "https://dashscope.aliyuncs.com/compatible-mode/v1": "DASHSCOPE_API_KEY",
};

export default function ModelConnection({ initial, onSave, pending, message }: {
  initial: Connection; onSave: (value: Connection) => void; pending: boolean; message: string | null;
}) {
  const [protocol, setProtocol] = useState(initial.protocol);
  const [base, setBase] = useState(initial.base_url);
  const [model, setModel] = useState(initial.default_model || initial.models.classify);
  const [overrides, setOverrides] = useState<Partial<Models>>(() => Object.fromEntries(
    taskKeys.filter(k => initial.models[k] !== (initial.default_model || initial.models.classify)).map(k => [k, initial.models[k]])
  ));
  const [jsonMode, setJsonMode] = useState(initial.json_mode);
  const cleanBase = base.trim().replace(/\/+$/, "");
  const local = /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(\/|$)/i.test(cleanBase)
    && ["chat", "responses", "ollama"].includes(protocol);
  const keyName = keyNames[cleanBase];
  function save(event: React.FormEvent) {
    event.preventDefault();
    const models = Object.fromEntries(taskKeys.map(k => [k, overrides[k]?.trim() || model.trim()])) as Models;
    onSave({ default_model: model.trim(), protocol, base_url: cleanBase, models, json_mode: jsonMode });
  }
  return <form onSubmit={save} className="model-connection">
    <div className="model-fields">
      <label>接口协议<select className="input" value={protocol} onChange={event => {
        const next = event.target.value as Protocol;
        const sameFamily = [protocol, next].every(value => value === "chat" || value === "responses");
        setProtocol(next);
        setBase(next === initial.protocol ? initial.base_url : protocols[next][1]);
        if (!sameFamily) {
          const restore = next === initial.protocol;
          const original = initial.default_model || initial.models.classify;
          setModel(restore ? original : "");
          setOverrides(restore ? Object.fromEntries(
            taskKeys.filter(k => initial.models[k] !== original).map(k => [k, initial.models[k]])
          ) : {});
        }
      }}>{Object.entries(protocols).map(([key, [label]]) => <option key={key} value={key}>{label}</option>)}</select></label>
      <label>服务根地址<input className="input" type="url" list="model-bases" value={base} required
        onChange={event => setBase(event.target.value)} /></label>
      <datalist id="model-bases">{[...new Set([protocols[protocol][1], ...(protocol === "chat" ? [
        "https://api.deepseek.com", "https://dashscope.aliyuncs.com/compatible-mode/v1", "http://localhost:1234/v1"
      ] : [])])].map(url => <option key={url} value={url}/>)}</datalist>
    </div>
    <p>填写服务商提供的根地址，例如 {protocols[protocol][1]}。也可粘贴完整调用地址，保存时会识别路径。</p>
    <p>{local ? "本机服务支持免密调用。" : keyName ? <>在服务端环境变量或 .env 中设置 <code>{keyName}</code>，然后重启服务。</> :
      <>自定义网关请在服务端 .env 中将 <code>IW_AI_BASE_URL</code> 设为上面的根地址，并设置 <code>IW_AI_API_KEY</code>，然后重启服务。</>}</p>
    <label>默认模型<input className="input" required maxLength={256} value={model} onChange={e => setModel(e.target.value)}
      placeholder="填写此服务提供的模型标识"/></label>
    <details><summary>分任务模型与 JSON 输出</summary>
      <div className="model-fields">{taskKeys.map(k => <label key={k}>{tasks[k]}模型
        <input className="input" maxLength={256} value={overrides[k] || ""} placeholder={model || "沿用默认模型"}
          onChange={e => setOverrides({ ...overrides, [k]: e.target.value })}/></label>)}
        {protocol === "anthropic" ? <p>Messages 接口通过任务提示词请求 JSON，返回内容由工作台校验。</p> : <label>JSON 输出<select className="input" value={jsonMode} onChange={e => setJsonMode(e.target.value)}>
          <option value="auto">自动兼容</option><option value="on">使用协议的 JSON 参数</option>
          <option value="off">仅通过提示词请求 JSON</option>
        </select></label>}
      </div>
    </details>
    <div><button className="btn btn-primary" disabled={pending || !model.trim()}>保存模型连接</button>
      {message && <span role="status" className="ml-3">{message}</span>}</div>
  </form>;
}
