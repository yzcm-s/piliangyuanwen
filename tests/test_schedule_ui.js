const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

const source = fs.readFileSync("static/app.js", "utf8");
const apiSource = source.slice(source.indexOf("async function api("), source.indexOf("function localDateString("));
const createSource = source.slice(source.indexOf("async function createSchedule()"), source.indexOf("function selectSchedule("));

async function runScenario({ now, confirm }) {
  const calls = [];
  const elements = {
    scheduleRunAt: { value: "2030-01-01T11:00", focus() {} },
    inputText: { value: "12345", focus() {} },
    platformSelect: { value: "15" }, parseModeSelect: { value: "custom" },
    columnPresetSelect: { value: "" }, columnOrderInput: { value: "ID" },
    schedulesStatus: { textContent: "" }, createScheduleBtn: { disabled: false },
    schedulesPanel: { classList: { remove() {} } }, toggleSchedulesBtn: { textContent: "" },
  };
  const response = (status, data) => ({ ok: status >= 200 && status < 300, status, text: async () => JSON.stringify(data) });
  const ctx = vm.createContext({
    state: { selectedScheduleId: "", schedules: [] },
    $: (id) => elements[id] || null, asArray: (value) => Array.isArray(value) ? value : [],
    saveWorkFormStateNow: async () => {}, renderSchedules() {}, showLoginPanel() {},
    window: { confirm: () => confirm },
    fetch: async (path, options) => {
      calls.push({ path, options });
      if (path.includes("?limit=1")) return response(200, { server_now: now, schedules: [] });
      const payload = JSON.parse(options.body);
      if (!payload.allow_skip_duplicates) return response(409, { detail: {
        code: "schedule_duplicates", message: "duplicate", duplicates: [{ book_id: "12345", status: "pending" }],
      } });
      return response(200, { schedule: { schedule_id: "test", created_count: 1, skipped_duplicate: 1 }, schedules: [] });
    },
  });
  vm.runInContext(`${apiSource}\n${createSource}`, ctx);
  await vm.runInContext("createSchedule()", ctx);
  return { calls, elements };
}

(async () => {
  const confirmed = await runScenario({ now: "2030-01-01T10:00:00", confirm: true });
  assert.strictEqual(confirmed.calls.length, 3);
  assert.strictEqual(JSON.parse(confirmed.calls[2].options.body).allow_skip_duplicates, true);
  assert.match(confirmed.elements.schedulesStatus.textContent, /跳过已有任务 1/);

  const cancelled = await runScenario({ now: "2030-01-01T10:00:00", confirm: false });
  assert.strictEqual(cancelled.calls.length, 2);
  assert.match(cancelled.elements.schedulesStatus.textContent, /已取消创建定时/);

  const expired = await runScenario({ now: "2030-01-01T11:01:00", confirm: true });
  assert.strictEqual(expired.calls.length, 1);
  assert.match(expired.elements.schedulesStatus.textContent, /必须晚于服务器当前时间/);
  console.log("schedule UI checks passed");
})().catch((error) => { console.error(error); process.exit(1); });
