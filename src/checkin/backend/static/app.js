/* Dashboard điểm danh cổng trường (Vue 3, không cần build). */
const { createApp, ref, reactive, computed, onMounted, onUnmounted, watch, nextTick } = Vue;

// ---------------------------------------------------------------- tiện ích

async function api(path, opts = {}) {
  const init = { credentials: "same-origin", ...opts, headers: { ...(opts.headers || {}) } };
  if (opts.json !== undefined) {
    init.body = JSON.stringify(opts.json);
    init.headers["Content-Type"] = "application/json";
    init.method = init.method || "POST";
  }
  const r = await fetch(path, init);
  if (r.status === 401 && !path.endsWith("/login")) {
    window.dispatchEvent(new Event("unauthorized"));
  }
  if (r.status === 204) return null;
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    let msg = data && data.detail ? data.detail : data;
    if (Array.isArray(msg)) msg = msg.map((d) => `${(d.loc || []).slice(-1)[0]}: ${d.msg}`).join("; ");
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

function qs(params) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") p.append(k, v);
  return p.toString();
}

// Tải file từ API (giữ thông báo lỗi của máy chủ thay vì mở trang JSON)
async function download(path) {
  const r = await fetch(path, { credentials: "same-origin" });
  if (r.status === 401) window.dispatchEvent(new Event("unauthorized"));
  if (!r.ok) {
    let msg = r.statusText;
    try { const d = await r.json(); msg = d.detail || msg; } catch (_) { /* không phải JSON */ }
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  const cd = r.headers.get("content-disposition") || "";
  const m = cd.match(/filename\*=UTF-8''([^;]+)/i) || cd.match(/filename="?([^";]+)"?/i);
  const name = m ? decodeURIComponent(m[1]) : "bao_cao";
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a"); a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// Nút xuất báo cáo nề nếp theo ngày: Excel đầy đủ hoặc từng bảng CSV
const ReportExport = {
  props: ["dayFrom", "dayTo", "classId"],
  template: `<div class="rx">
    <button type="button" class="primary" :disabled="busy" @click="get('xlsx')"><span class="ico" v-html="ICONS.download"></span>{{ busy ? 'Đang xuất…' : label }}</button>
    <details class="rx-more"><summary>CSV</summary>
      <div class="rx-menu"><a v-for="(l, k) in SHEETS" :key="k" @click="get('csv', k)">{{ l }}</a></div>
    </details>
    <span class="error small" v-if="error">{{ error }}</span>
  </div>`,
  setup(props) {
    const busy = ref(false); const error = ref("");
    const SHEETS = { attendance: "Điểm danh", violations: "Vi phạm", events: "Lượt vào", classes: "Theo lớp" };
    const label = computed(() => (!props.dayTo || props.dayTo === props.dayFrom ? "Xuất báo cáo ngày (Excel)" : "Xuất báo cáo (Excel)"));
    const get = async (format, sheet) => {
      error.value = ""; busy.value = true;
      try { await download("/api/reports/daily?" + qs({ day: props.dayFrom, date_to: props.dayTo, class_id: props.classId, format, sheet })); }
      catch (e) { error.value = e.message; }
      finally { busy.value = false; }
    };
    return { busy, error, label, get, SHEETS, ICONS };
  },
};

const fmtTime = (iso) => (iso ? new Date(iso).toLocaleTimeString("vi-VN", { hour12: false }) : "");
const fmtDateTime = (iso) => (iso ? new Date(iso).toLocaleString("vi-VN", { hour12: false }) : "");
const todayStr = () => new Date().toLocaleDateString("sv-SE");

const VTYPE = { uniform: "Đồng phục", vehicle: "Phương tiện", helmet: "Mũ bảo hiểm" };
const RESULT = { pass: "Đạt", fail: "Vi phạm", unknown: "Chưa rõ" };
const REASON = {
  model_not_available: "chưa có model",
  vehicle_not_registered: "chưa đăng ký xe",
  ai_over_50cc: "xe máy thường (trên 50cc, theo AI)",
  vehicle_subtype_unknown: "xe máy chưa rõ dáng (Cub hay xe thường)",
  vehicle_mismatch: "xe không khớp đăng ký",
  association_ambiguous: "không rõ ai đi xe nào",
  low_confidence: "độ tin cậy thấp",
  engine_cc_exceeded: "xe vượt dung tích cho phép",
  engine_cc_missing: "thiếu dung tích xe",
  vehicle_unresolved: "chưa xác định loại xe",
  head_not_visible: "không thấy rõ đầu",
  check_disabled: "chưa bật kiểm tra",
  label_needs_review: "mẫu áo cần giám thị xác nhận",
  person_too_small: "người quá nhỏ trong ảnh",
  no_frame: "không có ảnh",
};
// Mẫu áo cần giám thị xác nhận (giống policy uniform_review_labels mặc định; người đã nhận diện thì theo kết luận backend)
const UNIFORM_REVIEW = ["ao_the_duc"];
const UNIFORM = { dong_phuc_mua_dong: "đồng phục mùa đông", ao_doan: "áo Đoàn", ao_the_duc: "áo thể dục", khong_dong_phuc: "không mặc đồng phục" };
const VTYPE_AI = { di_bo: "Đi bộ", xe_dap: "Xe đạp", xe_dien: "Xe điện", xe_may_50cc: "Xe máy 50cc (dáng Cub)", xe_may_thuong: "Xe máy thường", xe_may: "Xe máy", chua_ro: "Chưa rõ" };
const VCLASS = { bicycle: "Xe đạp", electric_bike: "Xe điện", motorcycle: "Xe máy", walking: "Đi bộ" };
const ROLES = { admin: "Quản trị", gate_staff: "Nhân viên cổng", viewer: "Tra cứu" };

const Badge = {
  props: ["result"],
  template: `<span class="badge" :class="result">{{ label }}</span>`,
  computed: { label() { return RESULT[this.result] || this.result; } },
};

const ViolationBadges = {
  props: ["items"],
  components: { Badge },
  template: `<span class="checks">
    <span v-for="v in items" :key="v.violation_type" class="tag" :class="v.result"
      :title="RESULT[v.result] + (reason(v) ? ' · ' + reason(v) : '')"><i></i>{{ VTYPE[v.violation_type] }}</span>
    <span v-if="!items.length" class="tag none">Không áp dụng</span>
  </span>`,
  setup() {
    return { VTYPE, RESULT, reason: (v) => (v.detail && v.detail.reason ? REASON[v.detail.reason] || v.detail.reason : "") };
  },
};

// Màu riêng, ổn định theo chuỗi (ảnh đại diện, nhãn lớp)
const HUES = ["blue", "violet", "teal", "pink", "amber", "green", "orange"];
const hue = (s) => HUES[[...(s || "")].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7) % HUES.length];
const initials = (name) => (name ? name.trim().split(/\s+/).slice(-2).map((w) => w[0]).join("").toUpperCase() : "?");
const VICON = { walking: "🚶", bicycle: "🚲", electric_bike: "⚡", motorcycle: "🛵" };
function vehicleKey(ev) {
  const veh = (ev.violations || []).find((v) => v.violation_type === "vehicle");
  const obs = (ev.observations || {}).vehicle || {};
  if (veh && veh.detail && veh.detail.mode) return veh.detail.mode;
  if (obs.association === "none" || !obs.association) return "walking";
  return AI_KEY[(obs.vehicle_type || {}).label] || obs.class || "unknown";
}
// Loại xe theo model nhóm xe ở chốt (đúng hơn lớp YOLO: YOLO gọi xe điện là "motorcycle")
const AI_KEY = { xe_dap: "bicycle", xe_dien: "electric_bike", xe_may: "motorcycle", xe_may_thuong: "motorcycle", xe_may_50cc: "motorcycle" };

const Avatar = {
  props: ["ev", "size"],
  template: `<img v-if="ev.evidence && ev.evidence.face_crop" class="av" loading="lazy" alt="" :src="'/api/events/' + ev.event_id + '/evidence/face_crop'">
    <span v-else class="av" :class="ev.person ? 'h-' + hue(ev.person.full_name) : 'h-none'" aria-hidden="true">{{ ev.person ? initials(ev.person.full_name) : '?' }}</span>`,
  methods: { hue, initials },
};

const ClassChip = {
  props: ["name"],
  template: `<span v-if="name" class="cls" :class="'h-' + hue(name + 'lop')">{{ name }}</span><span v-else class="muted">—</span>`,
  methods: { hue },
};

function vehicleText(ev) {
  const veh = (ev.violations || []).find((v) => v.violation_type === "vehicle");
  const obs = (ev.observations || {}).vehicle || {};
  if (veh && veh.detail && veh.detail.mode) return VCLASS[veh.detail.mode] || veh.detail.mode;
  if (obs.association === "none" || !obs.association) return VCLASS.walking;
  const ai = (obs.vehicle_type || {}).label;
  if (ai && VTYPE_AI[ai] && ai !== "chua_ro") return VTYPE_AI[ai];
  return VCLASS[obs.class] || obs.class || "?";
}

// ---------------------------------------------------------------- bảng sự kiện

const EventTable = {
  props: ["events", "flashIds"],
  emits: ["open"],
  components: { Badge, ViolationBadges, Avatar, ClassChip },
  template: `<div class="tablewrap"><table class="events">
    <thead><tr><th scope="col">Người</th><th scope="col">Giờ</th><th scope="col">Lớp</th><th scope="col">Nhận diện</th><th scope="col">Phương tiện</th><th scope="col">Kiểm tra nội quy</th><th scope="col">Camera</th></tr></thead>
    <tbody>
      <tr v-for="e in events" :key="e.event_id" class="clickable" tabindex="0" :class="[rowStatus(e), {enter: flashIds && flashIds.has(e.event_id)}]"
        @click="$emit('open', e.event_id)" @keydown.enter="$emit('open', e.event_id)">
        <td><div class="person"><Avatar :ev="e"/><div class="pname">
          <b v-if="e.person">{{ e.person.full_name }}</b><b v-else class="muted">Không xác định</b>
          <span v-if="e.person">{{ e.person.code }}<template v-if="e.person.person_type==='staff'"> · GV/NV</template></span>
          <span v-else>Người lạ / ảnh chưa đủ tin cậy</span></div></div></td>
        <td class="num">{{ fmtTime(e.occurred_at) }}<div class="small muted" v-if="showDate">{{ e.school_date }}</div></td>
        <td><ClassChip :name="e.person && e.person.class_name"/></td>
        <td><span class="tag" :class="e.face_status === 'pass' ? 'pass' : 'unknown'"><i></i>{{ e.face_status === 'pass' ? 'Đạt' : 'Chưa rõ' }} {{ (e.face_confidence || 0).toFixed(2) }}</span></td>
        <td><span class="veh" :class="'v-' + vehicleKey(e)"><i aria-hidden="true">{{ VICON[vehicleKey(e)] || '?' }}</i>{{ vehicleText(e) }}</span></td>
        <td><ViolationBadges :items="e.violations"/></td>
        <td class="muted">{{ e.camera_id }}</td>
      </tr>
      <tr v-if="!events.length" class="empty-row"><td colspan="7">Chưa có lượt vào</td></tr>
    </tbody>
  </table></div>`,
  computed: {
    showDate() { return this.events.some((e) => e.school_date !== (this.events[0] || {}).school_date); },
  },
  methods: {
    fmtTime,
    vehicleText,
    vehicleKey,
    rowStatus(e) {
      if ((e.violations || []).some((v) => v.result === "fail")) return "st-fail";
      return e.face_status === "pass" ? "st-pass" : "st-unknown";
    },
  },
  setup() { return { VICON }; },
};

// ---------------------------------------------------------------- chi tiết sự kiện + sửa khiếu nại

const EventDetail = {
  props: ["eventId", "user"],
  emits: ["close", "changed"],
  components: { Badge },
  template: `<div class="drawer-root" @keydown.esc="$emit('close')">
    <div class="scrim" @click="$emit('close')"></div>
    <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title">
      <div class="dh">
        <h3 id="drawer-title">Lượt vào lúc {{ ev ? fmtDateTime(ev.occurred_at) : '…' }}<template v-if="ev"> · {{ ev.camera_id }}</template></h3>
        <button class="x" ref="closeBtn" @click="$emit('close')" aria-label="Đóng">✕</button>
      </div>
      <div class="db" v-if="ev">
      <div class="evidence" v-if="ev.evidence.face_crop || ev.evidence.frame || ev.evidence.clip || ev.evidence.purged">
        <img v-if="ev.evidence.face_crop" class="face" :src="src('face_crop')">
        <img v-if="ev.evidence.frame" :src="src('frame')">
        <video v-if="ev.evidence.clip" :src="src('clip')" controls></video>
        <span v-if="ev.evidence.purged" class="muted">Bằng chứng đã bị xóa do quá thời hạn lưu</span>
      </div>
      <div class="grid two" style="margin-top:16px">
        <div>
          <h4>Nhận diện</h4>
          <p v-if="ev.person"><b>{{ ev.person.full_name }}</b> ({{ ev.person.code }}) {{ ev.person.class_name || '' }}
            <Badge result="pass"/> độ tin cậy {{ (ev.face_confidence||0).toFixed(3) }}</p>
          <p v-else><Badge result="unknown"/> Không đủ tin cậy để xác định (điểm cao nhất {{ (ev.face_confidence||0).toFixed(3) }})</p>
          <table>
            <thead><tr><th>Ứng viên</th><th>Điểm</th><th v-if="isAdmin"></th></tr></thead>
            <tbody>
              <tr v-for="c in ev.candidates" :key="c.person_id">
                <td>{{ c.full_name || ('#' + c.person_id) }} <span class="small muted">{{ c.code }} {{ c.class_name || '' }}</span></td>
                <td>{{ c.score.toFixed(3) }}</td>
                <td v-if="isAdmin"><button v-if="!ev.person || ev.person.person_id !== c.person_id" @click="assign(c.person_id, c.full_name)">Gán người này</button>
                  <button v-if="ev.evidence && ev.evidence.face_crop" @click="enroll(c.person_id, c.full_name)" title="Gán lượt này và thêm khuôn mặt vào FaceID của học sinh">Đăng ký FaceID</button></td>
              </tr>
              <tr v-if="!ev.candidates.length"><td colspan="3" class="muted">Không có ứng viên</td></tr>
            </tbody>
          </table>
          <div v-if="isAdmin" style="margin-top:12px">
            <div class="row">
              <input v-model="personQuery" placeholder="Tìm học sinh khác theo tên/mã" @input="searchPersons">
              <button v-if="ev.person" class="danger" @click="assign(null, 'không xác định')">Bỏ gán (unknown)</button>
            </div>
            <div v-for="p in personResults" :key="p.person_id" class="row small" style="margin-top:4px">
              <a @click="assign(p.person_id, p.full_name)">{{ p.full_name }}</a> <span class="muted">{{ p.code }} {{ p.class_name || '' }}</span>
              <button v-if="ev.evidence && ev.evidence.face_crop" class="x-sm" style="width:auto;padding:2px 8px" @click="enroll(p.person_id, p.full_name)">Đăng ký FaceID</button>
            </div>
          </div>
        </div>
        <div>
          <h4>Kiểm tra nội quy</h4>
          <table>
            <thead><tr><th>Loại</th><th>Kết quả</th><th>Chi tiết</th><th v-if="isAdmin">Sửa</th></tr></thead>
            <tbody>
              <tr v-for="v in ev.violations" :key="v.violation_id">
                <td>{{ VTYPE[v.violation_type] }}</td>
                <td><Badge :result="v.result"/></td>
                <td class="small">{{ detailText(v) }}</td>
                <td v-if="isAdmin">
                  <select v-model="fix[v.violation_id]">
                    <option value="">—</option>
                    <option v-for="r in ['pass','fail','unknown']" :value="r" :disabled="r===v.result">{{ RESULT[r] }}</option>
                  </select>
                  <button v-if="fix[v.violation_id]" @click="fixViolation(v)">Lưu</button>
                </td>
              </tr>
              <tr v-if="!ev.violations.length"><td colspan="4" :class="ev.exempt || (ev.person && ev.person.person_type === 'staff') ? 'ok' : 'muted'">{{ ev.exempt || (ev.person && ev.person.person_type === 'staff') ? '✓ Hợp lệ – thầy cô / nhân viên nhà trường (miễn kiểm tra nề nếp)' : 'Không áp dụng (người chưa xác định)' }}</td></tr>
            </tbody>
          </table>
          <h4>Thông tin kỹ thuật</h4>
          <div class="small muted">
            event_id {{ ev.event_id }} · track {{ ev.track_id }}<br>
            model {{ ev.model_version }} · luật v{{ ev.rule_version }}<br>
            <template v-if="ev.metrics.track_to_decision_s !== undefined">
              Thời gian từ khi thấy track đến khi có kết quả: {{ ev.metrics.track_to_decision_s }} s
              · suy luận TB {{ ev.metrics.infer_ms_avg }} ms/frame<br>
            </template>
            Phương tiện AI: {{ JSON.stringify(ev.observations.vehicle || {}) }}
          </div>
          <h4 v-if="ev.corrections.length">Lịch sử sửa</h4>
          <div v-for="c in ev.corrections" :key="c.correction_id" class="small">
            {{ fmtDateTime(c.corrected_at) }} · {{ c.target_type }} {{ JSON.stringify(c.value_before) }} → {{ JSON.stringify(c.value_after) }} · <i>{{ c.reason }}</i>
          </div>
        </div>
      </div>
      <p class="error" v-if="error">{{ error }}</p>
      </div>
      <p class="error db" v-else-if="error">{{ error }}</p>
    </aside>
  </div>`,
  setup(props, { emit }) {
    const ev = ref(null);
    const error = ref("");
    const fix = reactive({});
    const personQuery = ref("");
    const personResults = ref([]);
    const isAdmin = computed(() => props.user && props.user.role === "admin");
    const load = async () => {
      try { ev.value = await api(`/api/events/${props.eventId}`); } catch (e) { error.value = e.message; }
    };
    const askReason = (what) => {
      const r = prompt(`Lý do ${what} (bắt buộc, ví dụ: "Học sinh khiếu nại, đã đối chiếu ảnh/clip"):`);
      if (r === null) return null;
      if (r.trim().length < 3) { alert("Cần nhập lý do"); return null; }
      return r.trim();
    };
    const enroll = async (personId, name) => {
      error.value = "";
      if (!confirm(`Đăng ký khuôn mặt của lượt này vào FaceID của ${name}? Lượt này cũng được gán cho ${name}.`)) return;
      try { const r = await api(`/api/events/${props.eventId}/enroll`, { json: { person_id: personId } }); ev.value = await api(`/api/events/${props.eventId}`); alert(`Đã đăng ký FaceID cho ${name} (chất lượng ảnh ${r.quality}). Trạm sẽ nhận ra học sinh này từ lượt sau.`); }
      catch (e) { error.value = e.message; }
    };
    const assign = async (personId, name) => {
      const reason = askReason(`gán sự kiện cho ${name}`);
      if (!reason) return;
      try {
        await api(`/api/events/${props.eventId}/correct`, { json: { person_id: personId, reason } });
        personQuery.value = ""; personResults.value = [];
        await load(); emit("changed");
      } catch (e) { error.value = e.message; }
    };
    const fixViolation = async (v) => {
      const reason = askReason(`đổi ${VTYPE[v.violation_type]} thành "${RESULT[fix[v.violation_id]]}"`);
      if (!reason) return;
      try {
        await api(`/api/violations/${v.violation_id}/correct`, { json: { result: fix[v.violation_id], reason } });
        fix[v.violation_id] = "";
        await load(); emit("changed");
      } catch (e) { error.value = e.message; }
    };
    let timer = null;
    const searchPersons = () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        if (personQuery.value.length < 2) { personResults.value = []; return; }
        personResults.value = await api(`/api/persons?${qs({ q: personQuery.value, active: true, limit: 10 })}`);
      }, 250);
    };
    const detailText = (v) => {
      const d = v.detail || {};
      const parts = [];
      if (d.reason) parts.push(REASON[d.reason] || d.reason);
      if (d.ai_type) parts.push(`loại xe AI: ${VTYPE_AI[d.ai_type] || d.ai_type}${d.ai_type_confidence != null ? " (" + Number(d.ai_type_confidence).toFixed(2) + ")" : ""}`);
      else if (d.ai_class) parts.push(`AI: ${VCLASS[d.ai_class] || d.ai_class}`);
      if (d.ai_subtype) parts.push(`dáng xe AI: ${d.ai_subtype === "cub_50cc" ? "Cub 50cc" : "xe máy thường"}${d.ai_subtype_confidence ? " (" + Number(d.ai_subtype_confidence).toFixed(2) + ")" : ""}`);
      if (d.ai_label) parts.push(`AI: ${UNIFORM[d.ai_label] || d.ai_label}${v.violation_type === "uniform" && v.confidence != null ? " (" + Number(v.confidence).toFixed(2) + ")" : ""}`);
      if (d.mismatch === "subtype") parts.push("đăng ký xe 50cc nhưng camera thấy dáng xe máy thường");
      if (d.registered_class) parts.push(`đăng ký: ${VCLASS[d.registered_class]}${d.engine_cc ? " " + d.engine_cc + "cc" : ""}${d.plate_number ? " " + d.plate_number : ""}`);
      if (d.mode === "walking") parts.push("đi bộ");
      if (d.corrected) parts.push("đã sửa tay");
      return parts.join(" · ");
    };
    const src = (kind) => `/api/events/${props.eventId}/evidence/${kind}`;
    const closeBtn = ref(null);
    onMounted(() => { load(); nextTick(() => closeBtn.value && closeBtn.value.focus()); });
    return { ev, error, fix, isAdmin, assign, enroll, fixViolation, personQuery, personResults, searchPersons, detailText, src, fmtDateTime, VTYPE, RESULT, closeBtn };
  },
};

// ---------------------------------------------------------------- Tra cứu

const SearchView = {
  emits: ["open"],
  components: { EventTable },
  template: `<div>
    <section class="filterbox" aria-label="Bộ lọc tra cứu">
      <div class="fb-title"><span class="ico" v-html="ICONS.filter"></span>Bộ lọc</div>
      <div class="row">
        <label>Từ ngày<input type="date" v-model="f.day"></label>
        <label>Đến ngày<input type="date" v-model="f.date_to"></label>
        <label>Từ giờ<input type="time" v-model="f.time_from"></label>
        <label>Đến giờ<input type="time" v-model="f.time_to"></label>
        <label>Học sinh (tên/mã)<input v-model="f.q" placeholder="Nguyễn…" @keyup.enter="search(0)"></label>
        <label>Lớp<select v-model="f.class_id"><option value="">Tất cả</option><option v-for="c in classes" :value="c.class_id">{{ c.name }}</option></select></label>
        <label>Camera<select v-model="f.camera_id"><option value="">Tất cả</option><option v-for="c in cameras" :value="c.camera_id">{{ c.camera_id }}</option></select></label>
        <label>Nhận diện<select v-model="f.face_status"><option value="">Tất cả</option><option value="pass">Đã xác định</option><option value="unknown">Không xác định</option></select></label>
        <label>Loại kiểm tra<select v-model="f.violation_type"><option value="">Tất cả</option><option v-for="(l,k) in VTYPE" :value="k">{{ l }}</option></select></label>
        <label>Kết quả<select v-model="f.violation_result"><option value="">Tất cả</option><option v-for="(l,k) in RESULT" :value="k">{{ l }}</option></select></label>
        <label>Lý do<select v-model="f.violation_reason"><option value="">Tất cả</option><option v-for="(l,k) in REASON" :value="k">{{ l }}</option></select></label>
        <div class="fb-actions"><button class="primary" @click="search(0)"><span class="ico" v-html="ICONS.search"></span>Tìm</button><button @click="reset">Xóa lọc</button></div>
      </div>
    </section>
    <div class="panel">
      <div class="toolbar"><h2>Kết quả</h2><span class="muted">{{ total }} lượt vào</span></div>
      <EventTable :events="items" @open="$emit('open', $event)"/>
    </div>
    <div class="row" style="margin-top:-4px" v-if="total > limit">
      <button :disabled="offset===0" @click="search(offset - limit)">Trước</button>
      <span>{{ offset + 1 }}–{{ Math.min(offset + limit, total) }}</span>
      <button :disabled="offset + limit >= total" @click="search(offset + limit)">Sau</button>
    </div>
    <p class="error" v-if="error">{{ error }}</p>
  </div>`,
  setup() {
    const blank = () => ({ day: todayStr(), date_to: "", time_from: "", time_to: "", q: "", class_id: "", camera_id: "", face_status: "", violation_type: "", violation_result: "", violation_reason: "" });
    const f = reactive(blank());
    const items = ref([]); const total = ref(0); const offset = ref(0); const limit = 100;
    const classes = ref([]); const cameras = ref([]); const error = ref("");
    const search = async (off) => {
      error.value = "";
      try {
        const r = await api(`/api/events?${qs({ ...f, limit, offset: off })}`);
        items.value = r.items; total.value = r.total; offset.value = off;
      } catch (e) { error.value = e.message; }
    };
    const reset = () => { Object.assign(f, blank()); search(0); };
    onMounted(async () => {
      classes.value = await api("/api/classes"); cameras.value = await api("/api/cameras");
      search(0);
    });
    return { f, items, total, offset, limit, classes, cameras, search, reset, error, VTYPE, RESULT, REASON, ICONS };
  },
};

// ---------------------------------------------------------------- Điểm danh

const AttendanceView = {
  emits: ["open"],
  components: { ClassChip, ReportExport },
  template: `<div>
    <section class="filterbox" aria-label="Bộ lọc điểm danh">
      <div class="fb-title"><span class="ico" v-html="ICONS.filter"></span>Bộ lọc</div>
      <div class="row">
        <label>Ngày<input type="date" v-model="day" @change="load"></label>
        <label>Lớp<select v-model="classId" @change="load"><option value="">Tất cả</option><option v-for="c in classes" :value="c.class_id">{{ c.name }}</option></select></label>
        <label>Hiển thị<select v-model="show"><option value="">Tất cả</option><option value="present">Có mặt</option><option value="absent">Chưa ghi nhận</option></select></label>
        <div class="fb-actions"><ReportExport :dayFrom="day" :classId="classId"/></div>
      </div>
    </section>
    <div class="panel">
      <div class="toolbar"><h2>Điểm danh ngày {{ day.split('-').reverse().join('/') }}</h2><span><b>{{ present }}</b> / {{ rows.length }} có mặt</span></div>
      <div class="tablewrap"><table>
        <thead><tr><th>Mã</th><th>Họ tên</th><th>Lớp</th><th>Trạng thái</th><th>Giờ vào (lượt đầu)</th><th>Giờ ra (lượt cuối)</th></tr></thead>
        <tbody>
          <tr v-for="r in shown" :key="r.person_id">
            <td class="num">{{ r.code }}</td><td><b>{{ r.full_name }}</b></td><td><ClassChip :name="r.class_name"/></td>
            <td><span class="tag" :class="r.present ? 'pass' : 'unknown'"><i></i>{{ r.present ? 'Có mặt' : 'Chưa ghi nhận' }}</span></td>
            <td class="num"><a v-if="r.first_in_event_id" @click="$emit('open', r.first_in_event_id)">{{ fmtDateTime(r.first_in_at) }}</a></td>
            <td class="num">{{ r.last_at && r.last_at !== r.first_in_at ? fmtDateTime(r.last_at) : '' }}</td>
          </tr>
          <tr v-if="!shown.length"><td colspan="6" class="muted">Không có học sinh nào khớp bộ lọc</td></tr>
        </tbody>
      </table></div>
    </div>
    <p class="small muted">Ngày giờ hiển thị theo đồng hồ và múi giờ của máy tính đang mở giao diện; ngày điểm danh tính theo múi giờ của máy chủ. "Chưa ghi nhận" không đồng nghĩa với vắng: khi hệ thống lỗi các lớp điểm danh theo cách truyền thống.</p>
  </div>`,
  setup() {
    const day = ref(todayStr()); const classId = ref(""); const rows = ref([]); const classes = ref([]); const show = ref("");
    const load = async () => { rows.value = await api(`/api/attendance?${qs({ day: day.value, class_id: classId.value })}`); };
    const present = computed(() => rows.value.filter((r) => r.present).length);
    const shown = computed(() => rows.value.filter((r) => !show.value || (show.value === "present") === r.present));
    onMounted(async () => { classes.value = await api("/api/classes"); load(); });
    return { day, classId, rows, classes, load, present, shown, show, fmtTime, fmtDateTime, ICONS };
  },
};

// ---------------------------------------------------------------- Thống kê (dashboard biểu đồ)

const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const pct = (v) => (v === null || v === undefined ? "—" : `${(v * 100).toLocaleString("vi-VN", { maximumFractionDigits: 1 })}%`);
const ddmm = (iso) => iso.slice(8, 10) + "/" + iso.slice(5, 7);

// Một thẻ biểu đồ: Chart.js + nút xem dạng bảng (relief rule cho màu tương phản thấp)
const ChartCard = {
  props: ["title", "type", "labels", "datasets", "yPercent", "horizontal", "stacked", "note", "columns", "rows", "height", "valueLabels"],
  template: `<section class="chartcard">
    <div class="cc-head"><h3>{{ title }}</h3>
      <button class="ghost-btn" type="button" @click="asTable = !asTable" :aria-pressed="String(asTable)">
        <span class="ico" v-html="asTable ? ICONS.stats : ICONS.table"></span>{{ asTable ? 'Biểu đồ' : 'Bảng' }}</button></div>
    <p class="cc-note" v-if="note">{{ note }}</p>
    <div v-show="!asTable" class="cc-canvas" :style="{height: (horizontal ? Math.max(160, labels.length * 34 + 40) : height || 340) + 'px'}"><canvas ref="cv" role="img" :aria-label="title"></canvas></div>
    <div v-if="asTable" class="tablewrap cc-table"><table>
      <thead><tr><th v-for="c in columns" :key="c">{{ c }}</th></tr></thead>
      <tbody><tr v-for="(r, i) in rows" :key="i"><td v-for="(v, j) in r" :key="j" :class="{num: j > 0}">{{ v }}</td></tr>
        <tr v-if="!rows.length"><td :colspan="columns.length" class="muted">Không có dữ liệu</td></tr></tbody>
    </table></div>
  </section>`,
  setup(props) {
    const cv = ref(null); const asTable = ref(false);
    let chart = null;
    const draw = () => {
      if (chart) { chart.destroy(); chart = null; }
      if (!cv.value || !window.Chart) return;
      const ink = cssVar("--text"), muted = cssVar("--muted"), grid = cssVar("--line-soft"), surface = cssVar("--surface");
      const valueAxis = {
        beginAtZero: true, stacked: !!props.stacked, grid: { color: grid }, border: { display: false },
        ticks: { color: muted, precision: 0, callback: props.yPercent ? (v) => `${v}%` : undefined },
        max: props.yPercent ? 100 : undefined,
      };
      const catAxis = { stacked: !!props.stacked, grid: { display: false }, border: { color: cssVar("--th-line") }, ticks: { color: muted, autoSkip: true, maxRotation: 0, autoSkipPadding: 14, maxTicksLimit: 12 } };
      // Số ghi trên đầu mỗi cột (biểu đồ một dãy số)
      const valueLabels = {
        id: "valueLabels",
        afterDatasetsDraw(c) {
          const ctx = c.ctx;
          ctx.save(); ctx.fillStyle = ink; ctx.font = '600 11.5px "IBM Plex Sans", system-ui, sans-serif'; ctx.textAlign = "center"; ctx.textBaseline = "bottom";
          c.getDatasetMeta(0).data.forEach((bar, i) => { const v = c.data.datasets[0].data[i]; if (v) ctx.fillText(v, bar.x, bar.y - 3); });
          ctx.restore();
        },
      };
      chart = new window.Chart(cv.value, {
        type: props.type,
        plugins: props.valueLabels ? [valueLabels] : [],
        data: {
          labels: props.labels,
          datasets: props.datasets.map((d) => ({
            ...d,
            backgroundColor: cssVar(d.color), borderColor: props.type === "line" ? cssVar(d.color) : surface,
            borderWidth: props.type === "line" ? 2 : (props.stacked ? { top: 2, right: 0, bottom: 0, left: 0 } : 0),
            borderRadius: props.type === "bar" ? 4 : 0, borderSkipped: "start",
            pointRadius: props.type === "line" ? 4 : 0, pointHoverRadius: 6, pointBackgroundColor: cssVar(d.color), pointBorderColor: surface, pointBorderWidth: 2,
            tension: 0.25, maxBarThickness: 34, categoryPercentage: 0.7, barPercentage: 0.9, spanGaps: true,
          })),
        },
        options: {
          responsive: true, maintainAspectRatio: false, animation: { duration: 300 },
          layout: { padding: { top: props.valueLabels ? 16 : 0 } },
          indexAxis: props.horizontal ? "y" : "x",
          interaction: { mode: "index", intersect: false },
          plugins: {
            legend: { display: props.datasets.length > 1, position: "top", align: "start", labels: { color: ink, usePointStyle: true, pointStyle: "rectRounded", boxWidth: 10, boxHeight: 10 } },
            tooltip: { backgroundColor: cssVar("--bar"), titleColor: "#fff", bodyColor: "#e5ebf6", padding: 10, cornerRadius: 8, boxPadding: 4,
              callbacks: props.yPercent ? { label: (c) => ` ${c.dataset.label}: ${c.parsed[props.horizontal ? "x" : "y"]}%` } : {} },
          },
          scales: props.horizontal ? { x: valueAxis, y: catAxis } : { x: catAxis, y: valueAxis },
        },
      });
    };
    watch(() => [props.labels, props.datasets], () => nextTick(draw), { deep: true });
    watch(asTable, (t) => { if (!t) nextTick(draw); });
    const obs = new MutationObserver(() => draw());
    onMounted(() => {
      if (window.Chart) window.Chart.defaults.font.family = '"IBM Plex Sans", system-ui, sans-serif';
      draw();
      obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    });
    onUnmounted(() => { obs.disconnect(); if (chart) chart.destroy(); });
    return { cv, asTable, ICONS };
  },
};

const PersonPicker = {
  props: { modelValue: Object, personType: { type: String, default: "student" } },  // personType "" = mọi loại
  emits: ["update:modelValue"],
  template: `<div class="picker">
    <div v-if="modelValue" class="picked"><b>{{ modelValue.full_name }}</b><span class="muted">{{ modelValue.code }}</span>
      <button type="button" class="x-sm" @click="$emit('update:modelValue', null)" aria-label="Bỏ chọn học sinh">✕</button></div>
    <template v-else>
      <input v-model="q" placeholder="Gõ tên hoặc mã…" @input="find" @keydown.down.prevent="hi = Math.min(hi + 1, results.length - 1)" @keydown.up.prevent="hi = Math.max(hi - 1, 0)" @keydown.enter.prevent="choose(results[hi])" aria-label="Tìm học sinh">
      <ul v-if="results.length" class="picker-list" role="listbox">
        <li v-for="(p, i) in results" :key="p.person_id" role="option" :aria-selected="String(i === hi)" :class="{hi: i === hi}" @mousedown.prevent="choose(p)">
          <b>{{ p.full_name }}</b> <span class="muted">{{ p.code }} · {{ p.person_type === 'staff' ? (p.position || 'Thầy cô / NV') : (p.class_name || '—') }}</span></li>
      </ul>
    </template>
  </div>`,
  setup(props, { emit }) {
    const q = ref(""); const results = ref([]); const hi = ref(0); let t;
    const find = () => {
      clearTimeout(t);
      t = setTimeout(async () => {
        if (q.value.trim().length < 2) { results.value = []; return; }
        results.value = await api(`/api/persons?${qs({ q: q.value.trim(), person_type: props.personType, active: true, limit: 8 })}`); hi.value = 0;
      }, 200);
    };
    const choose = (p) => { if (!p) return; emit("update:modelValue", p); q.value = ""; results.value = []; };
    return { q, results, hi, find, choose };
  },
};

// Tỉ lệ có mặt (đường, trục trái %) + vi phạm (cột, trục phải) — 2 trục Y theo yêu cầu của nhà trường
const VIO_COLORS = { helmet: "--s2", vehicle: "--s3", uniform: "--s4" };
const MAX_COMPARE = 8;
const withAlpha = (hex, a) => (hex.startsWith("#") && hex.length === 7 ? hex + a : hex);

const AttendanceViolationCard = {
  props: ["series", "granularity", "lockedClass"],
  emits: ["update:granularity"],
  template: `<section class="chartcard wide">
    <div class="cc-head">
      <h3>Tỉ lệ có mặt &amp; vi phạm</h3>
      <div class="cc-tools">
        <label class="cc-field">Lớp
          <select v-model="mode" :disabled="!!lockedClass" aria-label="Chọn lớp cho biểu đồ">
            <option value="school">Toàn trường (gộp)</option>
            <option value="compare">So sánh tất cả các lớp</option>
            <option v-for="c in series.classes" :key="c.class_id" :value="String(c.class_id)">{{ c.name }}</option>
          </select></label>
        <div class="seg" role="group" aria-label="Gom theo">
          <button v-for="g in grans" :key="g.id" type="button" :aria-pressed="String(granularity === g.id)" @click="$emit('update:granularity', g.id)">{{ g.label }}</button>
        </div>
        <button class="ghost-btn" type="button" @click="asTable = !asTable" :aria-pressed="String(asTable)">
          <span class="ico" v-html="asTable ? ICONS.stats : ICONS.table"></span>{{ asTable ? 'Biểu đồ' : 'Bảng' }}</button>
      </div>
    </div>
    <p class="cc-note">Đường: tỉ lệ có mặt (trục trái, %) · Cột: số lượt vi phạm (trục phải)<template v-if="mode === 'compare'"> · mỗi lớp một màu</template><template v-if="hidden"> · đang hiện {{ MAX_COMPARE }}/{{ series.classes.length }} lớp, chọn từng lớp để xem các lớp còn lại</template></p>
    <div v-show="!asTable" class="cc-canvas" style="height: 340px"><canvas ref="cv" role="img" aria-label="Tỉ lệ có mặt và số vi phạm"></canvas></div>
    <div v-if="asTable" class="tablewrap cc-table"><table>
      <thead><tr><th v-for="c in table.columns" :key="c">{{ c }}</th></tr></thead>
      <tbody><tr v-for="(r, i) in table.rows" :key="i"><td v-for="(v, j) in r" :key="j" :class="{num: j > 0}">{{ v }}</td></tr>
        <tr v-if="!table.rows.length"><td :colspan="table.columns.length" class="muted">Không có dữ liệu</td></tr></tbody>
    </table></div>
  </section>`,
  setup(props) {
    const cv = ref(null); const asTable = ref(false); const mode = ref("school");
    const grans = [{ id: "day", label: "Ngày" }, { id: "week", label: "Tuần" }, { id: "month", label: "Tháng" }];
    let chart = null;
    watch(() => props.lockedClass, (c) => { mode.value = c ? String(c) : "school"; }, { immediate: true });
    const shownClasses = computed(() => props.series.classes.slice(0, MAX_COMPARE));
    const hidden = computed(() => mode.value === "compare" && props.series.classes.length > MAX_COMPARE);
    const block = computed(() => {
      if (mode.value === "school" || mode.value === "compare") return props.series.overall;
      return props.series.classes.find((c) => String(c.class_id) === mode.value) || props.series.overall;
    });
    const pctv = (r) => (r === null || r === undefined ? null : +(r * 100).toFixed(1));
    const datasets = () => {
      if (mode.value === "compare") {
        const out = [];
        shownClasses.value.forEach((c, i) => {
          const col = cssVar(`--s${i + 1}`);
          out.push({ type: "line", label: c.name, data: c.rate.map(pctv), yAxisID: "y", order: 0, borderColor: col, backgroundColor: col,
            borderWidth: 2, pointRadius: 3, pointHoverRadius: 6, pointBackgroundColor: col, pointBorderColor: cssVar("--surface"), pointBorderWidth: 2, tension: 0.25, spanGaps: true });
          out.push({ type: "bar", label: `${c.name} – vi phạm`, data: c.fails_total, yAxisID: "y2", order: 1, backgroundColor: withAlpha(col, "73"),
            borderRadius: 4, borderSkipped: "start", maxBarThickness: 14, categoryPercentage: 0.8, barPercentage: 0.9, legendHidden: true });
        });
        return out;
      }
      const b = block.value;
      const lineCol = cssVar("--s1");
      return [
        { type: "line", label: "Tỉ lệ có mặt", data: b.rate.map(pctv), yAxisID: "y", order: 0, borderColor: lineCol, backgroundColor: lineCol,
          borderWidth: 2, pointRadius: 4, pointHoverRadius: 6, pointBackgroundColor: lineCol, pointBorderColor: cssVar("--surface"), pointBorderWidth: 2, tension: 0.25, spanGaps: true },
        ...Object.entries(VIO_COLORS).map(([t, v]) => ({
          type: "bar", label: `Vi phạm: ${VTYPE[t]}`, data: b.fails[t], yAxisID: "y2", stack: "v", order: 1, backgroundColor: cssVar(v),
          borderColor: cssVar("--surface"), borderWidth: { top: 2, right: 0, bottom: 0, left: 0 }, borderRadius: 4, borderSkipped: "start",
          maxBarThickness: 30, categoryPercentage: 0.7, barPercentage: 0.9,
        })),
      ];
    };
    const table = computed(() => {
      const L = props.series.labels;
      if (mode.value === "compare") {
        return { columns: ["Kỳ", ...shownClasses.value.flatMap((c) => [`${c.name} có mặt`, `${c.name} vi phạm`])],
          rows: L.map((l, i) => [l, ...shownClasses.value.flatMap((c) => [pct(c.rate[i]), c.fails_total[i]])]) };
      }
      const b = block.value;
      return { columns: ["Kỳ", "Tỉ lệ có mặt", "Mũ bảo hiểm", "Phương tiện", "Đồng phục", "Tổng vi phạm"],
        rows: L.map((l, i) => [l, pct(b.rate[i]), b.fails.helmet[i], b.fails.vehicle[i], b.fails.uniform[i], b.fails_total[i]]) };
    });
    const draw = () => {
      if (chart) { chart.destroy(); chart = null; }
      if (!cv.value || !window.Chart) return;
      const ink = cssVar("--text"), muted = cssVar("--muted"), grid = cssVar("--line-soft");
      chart = new window.Chart(cv.value, {
        type: "bar",
        data: { labels: props.series.labels, datasets: datasets() },
        options: {
          responsive: true, maintainAspectRatio: false, animation: { duration: 300 },
          interaction: { mode: "index", intersect: false },
          plugins: {
            legend: { position: "top", align: "start",
              labels: { color: ink, usePointStyle: true, pointStyle: "rectRounded", boxWidth: 10, boxHeight: 10, filter: (it, data) => !data.datasets[it.datasetIndex].legendHidden } },
            tooltip: { backgroundColor: cssVar("--bar"), titleColor: "#fff", bodyColor: "#e5ebf6", padding: 10, cornerRadius: 8, boxPadding: 4,
              callbacks: { label: (c) => (c.dataset.yAxisID === "y" ? ` ${c.dataset.label}: ${c.parsed.y === null ? "—" : c.parsed.y + "%"}` : ` ${c.dataset.label}: ${c.parsed.y}`) } },
          },
          scales: {
            x: { stacked: mode.value !== "compare", grid: { display: false }, border: { color: cssVar("--th-line") }, ticks: { color: muted, maxRotation: 0, autoSkip: true, autoSkipPadding: 14, maxTicksLimit: 9 } },
            y: { position: "left", min: 0, max: 100, grid: { color: grid }, border: { display: false },
              title: { display: true, text: "Tỉ lệ có mặt (%)", color: muted, font: { weight: "600" } }, ticks: { color: muted, callback: (v) => `${v}%` } },
            y2: { position: "right", beginAtZero: true, stacked: mode.value !== "compare", grid: { drawOnChartArea: false }, border: { display: false },
              title: { display: true, text: "Số lượt vi phạm", color: muted, font: { weight: "600" } }, ticks: { color: muted, precision: 0 } },
          },
        },
      });
    };
    watch(() => [props.series, mode.value], () => nextTick(draw), { deep: true });
    watch(asTable, (t) => { if (!t) nextTick(draw); });
    const obs = new MutationObserver(() => draw());
    onMounted(() => { draw(); obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] }); });
    onUnmounted(() => { obs.disconnect(); if (chart) chart.destroy(); });
    return { cv, asTable, mode, grans, hidden, table, MAX_COMPARE, ICONS };
  },
};

const StatsView = {
  components: { ChartCard, PersonPicker, ClassChip, AttendanceViolationCard, ReportExport },
  template: `<div>
    <section class="filterbox" aria-label="Bộ lọc thống kê">
      <div class="fb-title"><span class="ico" v-html="ICONS.filter"></span>Bộ lọc</div>
      <div class="row">
        <div class="field"><span>Thời gian</span>
          <div class="seg" role="group" aria-label="Khoảng thời gian">
            <button v-for="p in presets" :key="p.id" type="button" :aria-pressed="String(preset === p.id)" @click="setPreset(p.id)">{{ p.label }}</button>
          </div></div>
        <label>Từ ngày<input type="date" v-model="f.date_from" @change="preset = 'custom'; load()"></label>
        <label>Đến ngày<input type="date" v-model="f.date_to" @change="preset = 'custom'; load()"></label>
        <label>Lớp<select v-model="f.class_id" @change="load"><option value="">Tất cả</option><option v-for="c in classes" :value="c.class_id">{{ c.name }}</option></select></label>
        <div class="field"><span>Học sinh</span><PersonPicker v-model="person"/></div>
        <label>Cổng / camera<select v-model="f.camera_id" @change="load"><option value="">Tất cả</option><option v-for="c in cameras" :value="c.camera_id">{{ c.gate_name }} ({{ c.camera_id }})</option></select></label>
        <div class="fb-actions"><ReportExport :dayFrom="f.date_from" :dayTo="f.date_to" :classId="f.class_id"/></div>
      </div>
    </section>
    <p class="error" v-if="error">{{ error }}</p>
    <template v-if="d">
      <div class="kpis">
        <div class="kpi blue"><span>Tỉ lệ có mặt</span><b>{{ pct(d.summary.attendance_rate) }}</b><small>{{ d.summary.present }} / {{ d.summary.expected }} lượt học sinh · {{ d.summary.school_days }} ngày học</small></div>
        <div class="kpi green"><span>Lượt vào</span><b>{{ d.summary.events.toLocaleString('vi-VN') }}</b><small>{{ d.summary.students }} học sinh trong phạm vi lọc</small></div>
        <div class="kpi amber"><span>Không xác định</span><b>{{ pct(d.summary.unknown_rate) }}</b><small>{{ d.summary.unknown }} lượt</small></div>
        <div class="kpi red"><span>Vi phạm</span><b>{{ d.summary.fails }}</b><small>mũ {{ vcount('helmet') }} · phương tiện {{ vcount('vehicle') }} · đồng phục {{ vcount('uniform') }}</small></div>
      </div>
      <div class="chartgrid">
        <AttendanceViolationCard :series="d.series" v-model:granularity="granularity" :lockedClass="f.class_id"/>
        <ChartCard title="Giờ đến trường" type="bar" :labels="d.arrivals.map(x => x.label)"
          :datasets="[{label: 'Số học sinh', data: d.arrivals.map(x => x.count), color: '--s1'}]"
          note="Lượt vào đầu tiên mỗi ngày của từng học sinh, gom theo 10 phút."
          :columns="['Khung giờ', 'Số học sinh']" :rows="d.arrivals.map(x => [x.label, x.count])"/>
      </div>
      <div class="grid two">
        <div class="panel">
          <div class="toolbar"><h2>Học sinh có nhiều vi phạm nhất</h2></div>
          <div class="tablewrap"><table><thead><tr><th>Học sinh</th><th>Lớp</th><th>Số vi phạm</th><th>Lần gần nhất</th></tr></thead>
            <tbody><tr v-for="r in d.top_fail" :key="r.person_id" class="clickable" @click="pickPerson(r)"><td><b>{{ r.full_name }}</b> <span class="muted small">{{ r.code }}</span></td>
              <td><ClassChip :name="r.class_name"/></td><td class="num">{{ r.fails }}</td><td class="num">{{ fmtDateTime(r.last_fail_at) }}</td></tr>
              <tr v-if="!d.top_fail.length"><td colspan="4" class="muted">Không có vi phạm trong khoảng thời gian này</td></tr></tbody></table></div>
        </div>
        <div class="panel">
          <div class="toolbar"><h2>Học sinh chưa ghi nhận nhiều ngày nhất</h2></div>
          <div class="tablewrap"><table><thead><tr><th>Học sinh</th><th>Lớp</th><th>Ngày chưa ghi nhận</th><th>Có mặt</th></tr></thead>
            <tbody><tr v-for="r in d.top_absent" :key="r.person_id" class="clickable" @click="pickPerson(r)"><td><b>{{ r.full_name }}</b> <span class="muted small">{{ r.code }}</span></td>
              <td><ClassChip :name="r.class_name"/></td><td class="num">{{ r.absent_days }} / {{ d.summary.school_days }}</td><td class="num">{{ r.present_days }}</td></tr>
              <tr v-if="!d.top_absent.length"><td colspan="4" class="muted">Mọi học sinh đều được ghi nhận đủ ngày</td></tr></tbody></table></div>
        </div>
      </div>
      <div class="panel" v-if="d.person_days && person">
        <div class="toolbar"><h2>Lịch sử điểm danh · {{ person.full_name }}</h2></div>
        <div class="daystrip">
          <span v-for="x in d.person_days" :key="x.date" class="day" :class="x.present ? 'on' : 'off'" :title="ddmm(x.date) + ': ' + (x.present ? 'có mặt lúc ' + fmtTime(x.first_in_at) : 'chưa ghi nhận')">
            <b>{{ ddmm(x.date) }}</b><small>{{ x.present ? fmtTime(x.first_in_at).slice(0, 5) : 'Chưa ghi nhận' }}</small></span>
        </div>
      </div>
      <p class="small muted">Ngày học = ngày có ít nhất một lượt vào trong toàn trường. "Chưa ghi nhận" không đồng nghĩa với vắng.</p>
    </template>
  </div>`,
  setup() {
    const presets = [{ id: "today", label: "Hôm nay" }, { id: "7", label: "7 ngày" }, { id: "30", label: "30 ngày" }, { id: "month", label: "Tháng này" }, { id: "custom", label: "Tùy chọn" }];
    const shift = (n) => { const x = new Date(); x.setDate(x.getDate() - n); return x.toLocaleDateString("sv-SE"); };
    const f = reactive({ date_from: shift(29), date_to: todayStr(), class_id: "", camera_id: "" });
    const preset = ref("30"); const person = ref(null); const granularity = ref("day");
    const classes = ref([]); const cameras = ref([]); const d = ref(null); const error = ref("");
    const load = async () => {
      error.value = "";
      try { d.value = await api(`/api/stats/dashboard?${qs({ ...f, granularity: granularity.value, person_id: person.value ? person.value.person_id : "" })}`); }
      catch (e) { error.value = e.message; }
    };
    const setPreset = (id) => {
      preset.value = id;
      if (id === "today") { f.date_from = todayStr(); f.date_to = todayStr(); }
      else if (id === "7") { f.date_from = shift(6); f.date_to = todayStr(); }
      else if (id === "30") { f.date_from = shift(29); f.date_to = todayStr(); }
      else if (id === "month") { f.date_from = todayStr().slice(0, 8) + "01"; f.date_to = todayStr(); }
      if (id !== "custom") load();
    };
    const pickPerson = (r) => { person.value = { person_id: r.person_id, full_name: r.full_name, code: r.code }; };
    watch(person, load);
    watch(granularity, load);
    const dayLabels = computed(() => (d.value ? d.value.daily.map((x) => ddmm(x.date)) : []));
    const vcount = (t) => ((d.value.summary.violations[t] || {}).fail || 0);
    onMounted(async () => { classes.value = await api("/api/classes"); cameras.value = await api("/api/cameras"); load(); });
    return { f, preset, presets, person, granularity, classes, cameras, d, error, load, setPreset, pickPerson, dayLabels, vcount, pct, ddmm, fmtTime, fmtDateTime, VCLASS, ICONS };
  },
};

// ---------------------------------------------------------------- Tổng quan (trang chủ)

// Vùng 1: hình trực tiếp có khung nhận diện do gateway gửi lên ~1 hình/giây
const CameraLive = {
  props: ["cameras"],
  template: `<section class="chartcard dash-card">
    <div class="cc-head">
      <h3>Camera trực tiếp<template v-if="cam"> – {{ cam.gate_name }}</template></h3>
      <div class="cc-tools">
        <select v-if="cameras.length > 1" v-model="camId" @change="pick" aria-label="Chọn camera">
          <option v-for="c in cameras" :key="c.camera_id" :value="c.camera_id">{{ c.gate_name }} ({{ c.camera_id }})</option></select>
        <span class="sig" :class="{off: !online}"><i></i>{{ online ? (fps ? fps + ' khung/giây' : 'Đang nhận hình') : 'Không có tín hiệu' }}</span>
      </div>
    </div>
    <div class="cam-view">
      <template v-if="online"><img :key="streamKey" :src="'/api/cameras/' + encodeURIComponent(camId) + '/mjpeg?k=' + streamKey" :alt="'Hình trực tiếp ' + (cam ? cam.gate_name : '')"><span class="live-badge">LIVE</span></template>
      <div v-else class="cam-empty">
        <span class="ico" v-html="ICONS.catalog"></span>
        <b>{{ cameras.length ? 'Chưa có hình trực tiếp' : 'Chưa khai báo camera' }}</b>
        <small v-if="cameras.length">Trạm nhận diện chưa chạy hoặc chưa chọn nguồn video (trang Giám sát)</small>
      </div>
    </div>
  </section>`,
  setup(props) {
    let saved = "";
    try { saved = localStorage.getItem("checkin-mon-cam") || ""; } catch (_) { /* không có localStorage */ }
    const camId = ref(saved);
    const pick = () => { try { localStorage.setItem("checkin-mon-cam", camId.value); } catch (_) { /* bỏ qua */ } };
    const online = ref(false); const fps = ref(null); const streamKey = ref(1);
    const cam = computed(() => props.cameras.find((c) => c.camera_id === camId.value) || null);
    watch(() => props.cameras, (cs) => {
      if (cs.length && !cs.some((c) => c.camera_id === camId.value)) camId.value = (cs.find((c) => c.is_active && (c.config || {}).mode === "lane") || cs.find((c) => c.is_active) || cs[0]).camera_id;
    }, { immediate: true });
    let timer = null; let alive = true; let was = false;
    const poll = async () => {
      if (camId.value && !document.hidden) {
        try {
          const s = await api(`/api/cameras/${encodeURIComponent(camId.value)}/live`);
          online.value = s.online; fps.value = s.fps ? Math.round(s.fps).toLocaleString("vi-VN") : null;
          if (s.online && !was) streamKey.value += 1;
          was = s.online;
        } catch (_) { online.value = false; was = false; }
      }
      if (alive) timer = setTimeout(poll, 2000);
    };
    watch(camId, () => { online.value = false; was = false; clearTimeout(timer); poll(); });
    onMounted(poll);
    onUnmounted(() => { alive = false; clearTimeout(timer); });
    return { camId, cam, online, fps, streamKey, pick, ICONS };
  },
};

const VSHORT = { helmet: "Không mũ BH", vehicle: "Sai phương tiện", uniform: "Sai đồng phục" };
// Thầy cô / nhân viên đã nhận diện: luôn đi luồng hợp lệ (backend gửi cờ exempt; bản ghi cũ suy từ loại người)
const isExemptEvent = (e) => !!e && (e.exempt === true || (e.exempt === undefined && !!e.person && e.person.person_type === "staff"));
function feedResult(e) {
  if (isExemptEvent(e)) return { tone: "pass", text: "Hợp lệ · Thầy cô" };
  const vs = e.violations || [];
  const fails = vs.filter((v) => v.result === "fail");
  if (fails.length) {
    return { tone: "fail", text: fails.map((v) => (v.violation_type === "vehicle" && ["ai_over_50cc", "engine_cc_exceeded"].includes((v.detail || {}).reason) ? "Xe >50cc" : VSHORT[v.violation_type])).join(" · ") };
  }
  if (!e.person) return { tone: "unknown", text: "Chưa xác định" };
  if (!vs.length) return { tone: "none", text: e.person.person_type === "staff" ? "GV/NV" : "Không kiểm tra" };
  if (vs.some((v) => v.result === "unknown")) return { tone: "unknown", text: "Cần xem lại" };
  return { tone: "pass", text: "Hợp lệ" };
}

// Vùng 2: các lượt vào mới nhất, bấm để mở chi tiết
const LatestEvents = {
  props: ["events", "flashIds"],
  emits: ["open"],
  components: { ClassChip },
  template: `<section class="chartcard dash-card">
    <div class="cc-head"><h3>Sự kiện mới nhất</h3><a class="cc-link" href="#search">Xem tất cả</a></div>
    <div class="tablewrap feed"><table class="feed-table">
      <thead><tr><th scope="col">Giờ</th><th scope="col">Học sinh</th><th scope="col">Lớp</th><th scope="col">Kết quả</th></tr></thead>
      <tbody>
        <tr v-for="e in events" :key="e.event_id" class="clickable" tabindex="0" :class="{enter: flashIds && flashIds.has(e.event_id)}"
          @click="$emit('open', e.event_id)" @keydown.enter="$emit('open', e.event_id)">
          <td class="num">{{ fmtTime(e.occurred_at) }}</td>
          <td><b v-if="e.person">{{ e.person.full_name }}</b><span v-else class="muted">Không xác định</span></td>
          <td><ClassChip :name="e.person && e.person.class_name"/></td>
          <td><span class="tag" :class="feedResult(e).tone"><i></i>{{ feedResult(e).text }}</span></td>
        </tr>
        <tr v-if="!events.length" class="empty-row"><td colspan="4">Chưa có lượt vào hôm nay</td></tr>
      </tbody>
    </table></div>
  </section>`,
  setup() { return { fmtTime, feedResult }; },
};

// Vùng 4: xếp hạng thi đua theo lớp từ thứ Hai tuần này; điểm = % lượt kiểm tra đạt
const ClassRanking = {
  props: ["refreshKey"],
  template: `<section class="chartcard dash-card">
    <div class="cc-head"><h3>Xếp hạng thi đua tuần này</h3><span class="muted small">điểm / 100</span></div>
    <p class="cc-note">Từ thứ Hai {{ ddmm(from) }}: phần trăm lượt kiểm tra đạt (mũ bảo hiểm, phương tiện, đồng phục).</p>
    <ol class="rank" v-if="rows.length">
      <li v-for="(r, i) in rows" :key="r.key" :class="{low: i === rows.length - 1 && rows.length > 1}">
        <span class="rk">#{{ i + 1 }}</span><b>{{ r.label }}</b>
        <span class="rbar"><span :style="{width: r.score + '%'}"></span></span>
        <span class="rs num">{{ r.score.toLocaleString('vi-VN', {minimumFractionDigits: 1, maximumFractionDigits: 1}) }}</span>
      </li>
    </ol>
    <p v-else class="muted empty-note">Chưa có lượt kiểm tra nào trong tuần</p>
  </section>`,
  setup(props) {
    const rows = ref([]);
    const monday = () => { const x = new Date(); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x.toLocaleDateString("sv-SE"); };
    const from = ref(monday());
    const load = async () => {
      from.value = monday();
      const r = await api(`/api/stats?${qs({ date_from: from.value, date_to: todayStr(), group_by: "class" })}`);
      rows.value = r.groups.filter((g) => g.key !== "-").map((g) => {
        const vs = Object.values(g.violations);
        const pass = vs.reduce((a, v) => a + v.pass, 0); const fail = vs.reduce((a, v) => a + v.fail, 0);
        return { key: g.key, label: g.label, checked: pass + fail, score: pass + fail ? (pass / (pass + fail)) * 100 : 0 };
      }).filter((g) => g.checked).sort((a, b) => b.score - a.score || b.checked - a.checked);
    };
    let t = null;
    watch(() => props.refreshKey, () => { clearTimeout(t); t = setTimeout(load, 5000); });
    onMounted(load);
    onUnmounted(() => clearTimeout(t));
    return { rows, from, ddmm };
  },
};

const LiveView = {
  props: ["user", "lastMessage"],
  emits: ["open"],
  components: { CameraLive, LatestEvents, ChartCard, ClassRanking },
  template: `<div>
    <div class="pagehead">
      <div><h1>Tổng quan hôm nay</h1><p class="sub">{{ todayLong }}</p></div>
      <span class="live" :class="{off: !connected}"><i></i>{{ connected ? 'Đang nhận trực tiếp' : 'Mất kết nối — đang thử lại' }}</span>
    </div>
    <div class="stats5">
      <div class="stat"><span>Lượt vào hôm nay</span><b :key="'t' + events.length">{{ events.length.toLocaleString('vi-VN') }}</b>
        <small class="muted">{{ people }} người · {{ unknown }} chưa xác định</small></div>
      <div class="stat"><span>Tỉ lệ tuân thủ</span><b>{{ checked ? pct(compliant / checked) : '—' }}</b>
        <small class="ok">{{ compliant }} / {{ checked }} lượt đạt hết</small></div>
      <div class="stat"><span>Vi phạm an toàn</span><b :key="'s' + safety">{{ safety }}</b>
        <small class="bad">Mũ BH {{ fails.helmet }} · phương tiện {{ fails.vehicle }}</small></div>
      <div class="stat"><span>Vi phạm nề nếp</span><b :key="'n' + fails.uniform">{{ fails.uniform }}</b>
        <small class="warn">Đồng phục · {{ uniformPeople }} học sinh</small></div>
      <div class="stat"><span>Thời gian xử lý TB</span><b>{{ latency.avg === null ? '—' : num1(latency.avg) + ' s' }}</b>
        <small class="muted">{{ latency.avg === null ? 'chưa có số đo' : 'chậm nhất ' + num1(latency.max) + ' s' }}</small></div>
    </div>
    <div class="dash-grid">
      <CameraLive :cameras="cameras"/>
      <LatestEvents :events="events.slice(0, 50)" :flashIds="flashIds" @open="$emit('open', $event)"/>
      <ChartCard :title="'Lượt vi phạm theo khung giờ' + (slots.step ? ' (' + slots.step + ' phút)' : '')" type="bar" :height="300" :valueLabels="true"
        :labels="slots.labels" :datasets="[{label: 'Lượt vi phạm', data: slots.counts, color: '--s1'}]"
        :columns="['Khung giờ', 'Lượt vi phạm']" :rows="slots.labels.map((l, i) => [l, slots.counts[i]])"/>
      <ClassRanking :refreshKey="events.length"/>
    </div>
  </div>`,
  setup(props) {
    const events = ref([]);
    const flashIds = ref(new Set());
    const cameras = ref([]);
    const connected = ref(false);
    // Ngày đông có thể quá 1000 lượt: tải từng trang tới hết
    const load = async () => {
      const all = [];
      for (let off = 0; off < 10000; off += 1000) {
        const r = await api(`/api/events?${qs({ limit: 1000, offset: off })}`);
        all.push(...r.items);
        if (all.length >= r.total || !r.items.length) break;
      }
      events.value = all;
    };
    const failed = (e, t) => (e.violations || []).some((v) => v.result === "fail" && (!t || v.violation_type === t));
    const unknown = computed(() => events.value.filter((e) => e.face_status !== "pass").length);
    const people = computed(() => new Set(events.value.filter((e) => e.person).map((e) => e.person.person_id)).size);
    const checked = computed(() => events.value.filter((e) => (e.violations || []).length).length);
    const compliant = computed(() => events.value.filter((e) => (e.violations || []).length && !failed(e)).length);
    const fails = computed(() => {
      const out = { helmet: 0, vehicle: 0, uniform: 0 };
      for (const e of events.value) for (const v of e.violations || []) if (v.result === "fail" && v.violation_type in out) out[v.violation_type] += 1;
      return out;
    });
    const safety = computed(() => fails.value.helmet + fails.value.vehicle);
    const uniformPeople = computed(() => new Set(events.value.filter((e) => e.person && failed(e, "uniform")).map((e) => e.person.person_id)).size);
    const latency = computed(() => {
      const xs = events.value.map((e) => (e.metrics || {}).track_to_decision_s ?? (e.metrics || {}).present_to_decision_s).filter((x) => typeof x === "number");
      return xs.length ? { avg: xs.reduce((a, b) => a + b, 0) / xs.length, max: Math.max(...xs) } : { avg: null, max: null };
    });
    // Vùng 3: lượt có vi phạm gom theo khung giờ; khung rộng dần khi khoảng thời gian dài
    const slots = computed(() => {
      const mins = events.value.filter((e) => failed(e)).map((e) => { const d = new Date(e.occurred_at); return d.getHours() * 60 + d.getMinutes(); });
      if (!mins.length) return { labels: [], counts: [], step: 0 };
      const lo = Math.min(...mins), hi = Math.max(...mins);
      const step = hi - lo <= 180 ? 10 : hi - lo <= 480 ? 30 : 60;
      const start = Math.floor(lo / step) * step;
      const n = Math.floor((hi - start) / step) + 1;
      const counts = new Array(n).fill(0);
      for (const m of mins) counts[Math.floor((m - start) / step)] += 1;
      const hhmm = (m) => `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
      return { labels: counts.map((_, i) => hhmm(start + i * step)), counts, step };
    });
    const num1 = (x) => x.toLocaleString("vi-VN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
    const todayLong = new Date().toLocaleDateString("vi-VN", { weekday: "long", day: "2-digit", month: "2-digit", year: "numeric" });
    watch(() => props.lastMessage, (m) => {
      if (!m) return;
      if (m.type === "_status") { connected.value = m.data; return; }
      if (m.type !== "event" && m.type !== "event_updated") return;
      const ev = m.data;
      if (ev.school_date !== (events.value[0] || ev).school_date && events.value.length) return;
      const i = events.value.findIndex((e) => e.event_id === ev.event_id);
      if (i >= 0) events.value[i] = ev; else events.value.unshift(ev);
      flashIds.value = new Set([ev.event_id]);
      setTimeout(() => { if (flashIds.value.has(ev.event_id)) flashIds.value = new Set(); }, 1600);
    });
    onMounted(async () => { await load(); cameras.value = await api("/api/cameras"); connected.value = true; });
    return { events, flashIds, cameras, connected, unknown, people, checked, compliant, fails, safety, uniformPeople, latency, slots, num1, pct, todayLong };
  },
};

// ---------------------------------------------------------------- Đăng ký khuôn mặt (upload / webcam)

const FaceEnroll = {
  props: ["person"],
  emits: ["done"],
  template: `<div>
    <div class="row" style="margin-bottom:8px">
      <button @click="startCam" v-if="!stream">Bật webcam</button>
      <button @click="stopCam" v-else>Tắt webcam</button>
      <label class="row" style="flex-direction:row">hoặc chọn ảnh <input type="file" accept="image/*" multiple @change="onFiles"></label>
    </div>
    <div class="webcam">
      <div v-show="stream">
        <video ref="video" autoplay playsinline muted></video>
        <div class="row"><button class="primary" @click="capture">Chụp</button><span class="small muted">Nhìn thẳng, rồi hơi quay trái/phải; đủ sáng, không che mặt</span></div>
      </div>
      <div class="shots">
        <div v-for="(s,i) in shots" :key="i" class="shot" :class="s.check ? (s.check.ok ? 'good':'bad') : ''" :title="s.check ? (s.check.ok ? 'Đạt, điểm ' + s.check.score : s.check.issues.join('; ')) : 'Đang kiểm tra...'">
          <img :src="s.url"><button class="x" @click="shots.splice(i,1)">×</button>
          <div class="small" :class="s.check && s.check.ok ? 'ok':'error'" style="max-width:96px">{{ s.check ? (s.check.ok ? 'Đạt' : s.check.issues[0]) : '...' }}</div>
        </div>
      </div>
    </div>
    <div class="row" style="margin-top:8px">
      <button class="primary" :disabled="!goodShots.length || busy" @click="submit">Đăng ký {{ goodShots.length }} ảnh đạt</button>
      <span class="small muted">Nên có ít nhất 3-5 ảnh ở nhiều góc và điều kiện sáng.</span>
    </div>
    <p class="error" v-if="error">{{ error }}</p>
    <p class="ok" v-if="msg">{{ msg }}</p>
  </div>`,
  setup(props, { emit }) {
    const video = ref(null); const stream = ref(null); const shots = ref([]);
    const error = ref(""); const msg = ref(""); const busy = ref(false);
    const goodShots = computed(() => shots.value.filter((s) => s.check && s.check.ok));
    const check = async (shot) => {
      const fd = new FormData(); fd.append("file", shot.blob, "shot.jpg");
      try { shot.check = await api("/api/faces/check", { method: "POST", body: fd }); }
      catch (e) { shot.check = { ok: false, issues: [e.message] }; }
    };
    const add = (blob) => {
      const s = reactive({ blob, url: URL.createObjectURL(blob), check: null });
      shots.value.push(s); check(s);
    };
    const startCam = async () => {
      error.value = "";
      try {
        stream.value = await navigator.mediaDevices.getUserMedia({ video: { width: 1280, height: 720 } });
        await nextTick(); video.value.srcObject = stream.value;
      } catch (e) { error.value = "Không mở được webcam: " + e.message; }
    };
    const stopCam = () => { if (stream.value) stream.value.getTracks().forEach((t) => t.stop()); stream.value = null; };
    const capture = () => {
      const v = video.value; const c = document.createElement("canvas");
      c.width = v.videoWidth; c.height = v.videoHeight; c.getContext("2d").drawImage(v, 0, 0);
      c.toBlob((b) => add(b), "image/jpeg", 0.95);
    };
    const onFiles = (e) => { for (const f of e.target.files) add(f); e.target.value = ""; };
    const submit = async () => {
      busy.value = true; error.value = ""; msg.value = "";
      const fd = new FormData();
      goodShots.value.forEach((s, i) => fd.append("files", s.blob, `face_${i}.jpg`));
      try {
        const r = await api(`/api/persons/${props.person.person_id}/faces`, { method: "POST", body: fd });
        const ok = r.results.filter((x) => x.accepted).length;
        msg.value = `Đã đăng ký ${ok}/${r.results.length} ảnh. gallery_version = ${r.gallery_version}`;
        shots.value = shots.value.filter((s) => !(s.check && s.check.ok));
        emit("done");
      } catch (e) { error.value = e.message; }
      busy.value = false;
    };
    onUnmounted(stopCam);
    return { video, stream, shots, goodShots, error, msg, busy, startCam, stopCam, capture, onFiles, submit };
  },
};

// ---------------------------------------------------------------- Học sinh / nhân sự

const PersonPanel = {
  props: ["personId", "classes", "user"],
  emits: ["changed", "open", "deleted"],
  components: { FaceEnroll, EventTable },
  template: `<div v-if="p">
    <div class="panel">
      <h2>{{ p.full_name }} <span class="muted small">{{ p.code }} · {{ p.person_type === 'staff' ? 'Thầy cô / nhân viên' + (p.position ? ' · ' + p.position : '') : 'Học sinh' }}</span></h2>
      <p v-if="p.person_type === 'staff'" class="small ok">✓ Thầy cô / nhân viên: nhận diện được khuôn mặt là luôn hợp lệ khi qua cổng (không xét mũ, xe, đồng phục).</p>
      <div class="row" v-if="isAdmin">
        <label>Họ tên<input v-model="edit.full_name"></label>
        <label>Mã<input v-model="edit.code"></label>
        <label>Loại<select v-model="edit.person_type"><option value="student">Học sinh</option><option value="staff">Thầy cô / NV</option></select></label>
        <label v-if="edit.person_type==='staff'">Chức vụ / bộ môn<input v-model="edit.position" placeholder="VD: Giáo viên Toán"></label>
        <label v-if="edit.person_type==='student'">Lớp<select v-model="edit.class_id"><option :value="null">—</option><option v-for="c in classes" :value="c.class_id">{{ c.name }}</option></select></label>
        <label>Ngày sinh<input type="date" v-model="edit.birth_date"></label>
        <label>Trạng thái<select v-model="edit.is_active"><option :value="true">Đang học/làm</option><option :value="false">Nghỉ (vô hiệu hóa)</option></select></label>
        <button class="primary" @click="save">Lưu</button>
      </div>
      <p v-if="!isAdmin && p.birth_date" class="small muted">Ngày sinh: {{ p.birth_date.split('-').reverse().join('/') }}</p>
      <p class="error" v-if="error">{{ error }}</p>
    </div>
    <div class="panel" v-if="isAdmin">
      <h2>Khuôn mặt đã đăng ký ({{ activeFaces }})</h2>
      <div class="shots" style="margin-bottom:12px">
        <div v-for="f in faces" :key="f.embedding_id" class="shot" :class="f.is_active ? 'good' : 'bad'" :title="'Chất lượng ' + f.quality_score + ' · ' + f.model_version">
          <img :src="'/api/faces/' + f.embedding_id + '/image'" loading="lazy">
          <div class="small"><span class="badge" :class="f.source === 'gate' ? 'pass' : ''" style="margin-right:4px">{{ f.source === 'gate' ? 'Tại trạm' : 'Tải lên' }}</span><a @click="toggleFace(f)">{{ f.is_active ? 'Vô hiệu' : 'Kích hoạt' }}</a></div>
        </div>
        <span v-if="!faces.length" class="muted">Chưa có ảnh</span>
      </div>
      <FaceEnroll :person="p" @done="loadFaces"/>
    </div>
    <div class="panel" v-if="p.person_type === 'student'">
      <h2>Xe đã đăng ký</h2>
      <table>
        <thead><tr><th>Loại</th><th>Dung tích</th><th>Biển số</th><th>Ảnh</th><th>Xác nhận</th><th>Trạng thái</th><th v-if="isAdmin"></th></tr></thead>
        <tbody>
          <tr v-for="v in vehicles" :key="v.vehicle_id">
            <td>{{ VCLASS[v.vehicle_class] }}</td><td>{{ v.engine_cc ? v.engine_cc + ' cc' : '' }}</td><td>{{ v.plate_number }}</td>
            <td><a v-if="v.image_path" :href="'/api/vehicles/' + v.vehicle_id + '/image'" target="_blank">Xem</a>
                <input v-if="isAdmin" type="file" accept="image/*" @change="uploadVehicleImage(v, $event)" style="width:180px"></td>
            <td><span v-if="v.verified_at" class="badge pass">Đã xác nhận</span><button v-else-if="isAdmin" @click="verify(v)">Xác nhận</button><span v-else class="badge unknown">Chưa</span></td>
            <td>{{ v.is_active ? 'Đang dùng' : 'Ngừng' }}</td>
            <td v-if="isAdmin"><button @click="toggleVehicle(v)">{{ v.is_active ? 'Ngừng dùng' : 'Dùng lại' }}</button></td>
          </tr>
          <tr v-if="!vehicles.length"><td colspan="7" class="muted">Chưa đăng ký xe (đi bộ hoặc chưa khai báo)</td></tr>
        </tbody>
      </table>
      <div class="row" v-if="isAdmin" style="margin-top:8px">
        <select v-model="nv.vehicle_class"><option v-for="(l,k) in VCLASSREG" :value="k">{{ l }}</option></select>
        <input v-if="nv.vehicle_class==='motorcycle'" type="number" v-model.number="nv.engine_cc" placeholder="Dung tích (cc)" style="width:130px">
        <input v-model="nv.plate_number" placeholder="Biển số (nếu có)" style="width:150px">
        <button @click="addVehicle">Thêm xe</button>
      </div>
    </div>
    <div class="panel">
      <h2>Lịch sử lượt vào (30 ngày)</h2>
      <EventTable :events="history" @open="$emit('open', $event)"/>
    </div>
    <div class="panel danger-zone" v-if="isAdmin">
      <div class="toolbar"><h2>Xóa khỏi cơ sở dữ liệu</h2><button v-if="!del.open" type="button" class="danger" @click="del.open = true">Xóa người này…</button></div>
      <p class="small muted" v-if="!del.open">Khác với “Nghỉ (vô hiệu hóa)”: xóa hẳn hồ sơ, toàn bộ ảnh và dữ liệu khuôn mặt (FaceID), xe đã đăng ký và điểm danh. Không hoàn tác được.</p>
      <div v-else class="dz-box">
        <p>Xóa hẳn <b>{{ p.full_name }}</b> ({{ p.code }}): {{ faces.length }} ảnh khuôn mặt, {{ vehicles.length }} xe, điểm danh. Các trạm sẽ không nhận ra người này nữa sau lần đồng bộ kế tiếp.</p>
        <label class="dz-check"><input type="checkbox" v-model="del.events"> Xóa luôn lịch sử lượt vào và ảnh bằng chứng của người này</label>
        <p class="small muted">{{ del.events ? 'Lượt vào, vi phạm và ảnh chụp tại cổng của người này bị xóa; số liệu thống kê các ngày cũ thay đổi theo.' : 'Giữ lượt vào để thống kê toàn trường không đổi, nhưng gỡ tên: các lượt chuyển thành “không xác định”.' }}</p>
        <label><span>Gõ mã <b>{{ p.code }}</b> để xác nhận</span><input v-model.trim="del.confirm" :placeholder="p.code" autocomplete="off"></label>
        <div class="row" style="margin-top:8px"><button type="button" class="danger" :disabled="del.confirm !== p.code || del.busy" @click="remove">{{ del.busy ? 'Đang xóa…' : 'Xóa vĩnh viễn' }}</button><button type="button" @click="Object.assign(del, { open: false, confirm: '', events: false })">Hủy</button></div>
      </div>
    </div>
  </div>`,
  setup(props, { emit }) {
    const p = ref(null); const faces = ref([]); const vehicles = ref([]); const history = ref([]);
    const edit = reactive({}); const error = ref("");
    const del = reactive({ open: false, events: false, confirm: "", busy: false });
    const nv = reactive({ vehicle_class: "bicycle", engine_cc: null, plate_number: "" });
    const isAdmin = computed(() => props.user.role === "admin");
    const activeFaces = computed(() => faces.value.filter((f) => f.is_active).length);
    const load = async () => {
      p.value = await api(`/api/persons/${props.personId}`);
      Object.assign(edit, { full_name: p.value.full_name, code: p.value.code, person_type: p.value.person_type, class_id: p.value.class_id, is_active: p.value.is_active, birth_date: p.value.birth_date, position: p.value.position || "" });
      vehicles.value = await api(`/api/persons/${props.personId}/vehicles`);
      const from = new Date(); from.setDate(from.getDate() - 30);
      history.value = (await api(`/api/events?${qs({ person_id: props.personId, day: from.toLocaleDateString("sv-SE"), date_to: todayStr() })}`)).items;
      if (isAdmin.value) loadFaces();
    };
    const loadFaces = async () => { faces.value = await api(`/api/persons/${props.personId}/faces`); emit("changed"); };
    const save = async () => {
      error.value = "";
      const body = { ...edit, birth_date: edit.birth_date || null, position: edit.person_type === "staff" ? edit.position || null : null };
      try { await api(`/api/persons/${props.personId}`, { method: "PATCH", json: body }); await load(); emit("changed"); }
      catch (e) { error.value = e.message; }
    };
    const remove = async () => {
      error.value = ""; del.busy = true;
      try {
        const r = await api(`/api/persons/${props.personId}?` + qs({ delete_events: del.events }), { method: "DELETE" });
        alert(`Đã xóa ${p.value.full_name}: ${r.faces} ảnh khuôn mặt, ${r.vehicles} xe, ${r.attendance} ngày điểm danh` + (r.events_deleted ? `, ${r.events_deleted} lượt vào` : r.events_unlinked ? `; ${r.events_unlinked} lượt vào được gỡ tên` : "") + ".");
        emit("deleted", props.personId);
      } catch (e) { error.value = e.message; }
      finally { del.busy = false; }
    };
    const toggleFace = async (f) => { await api(`/api/faces/${f.embedding_id}?is_active=${!f.is_active}`, { method: "PATCH" }); loadFaces(); };
    const addVehicle = async () => {
      error.value = "";
      try {
        await api(`/api/persons/${props.personId}/vehicles`, { json: { vehicle_class: nv.vehicle_class, engine_cc: nv.vehicle_class === "motorcycle" ? nv.engine_cc : null, plate_number: nv.plate_number || null } });
        nv.plate_number = ""; nv.engine_cc = null; load();
      } catch (e) { error.value = e.message; }
    };
    const verify = async (v) => { await api(`/api/vehicles/${v.vehicle_id}/verify`, { method: "POST" }); load(); };
    const toggleVehicle = async (v) => { await api(`/api/vehicles/${v.vehicle_id}`, { method: "PATCH", json: { is_active: !v.is_active } }); load(); };
    const uploadVehicleImage = async (v, e) => {
      const fd = new FormData(); fd.append("file", e.target.files[0]);
      await api(`/api/vehicles/${v.vehicle_id}/image`, { method: "POST", body: fd }); load();
    };
    watch(() => props.personId, () => { Object.assign(del, { open: false, events: false, confirm: "" }); load(); });
    onMounted(load);
    return { p, faces, vehicles, history, edit, error, del, remove, nv, isAdmin, activeFaces, save, loadFaces, toggleFace, addVehicle, verify, toggleVehicle, uploadVehicleImage,
      VCLASS, VCLASSREG: { bicycle: "Xe đạp", electric_bike: "Xe điện", motorcycle: "Xe máy" } };
  },
};

const PersonsView = {
  props: ["user"],
  emits: ["open"],
  components: { PersonPanel },
  template: `<div class="pv">
    <aside class="panel pv-classes">
      <h2>Lớp học</h2>
      <button type="button" class="pv-cls" :class="{ on: sel === 'all' }" @click="pick('all')"><span>Tất cả</span><b>{{ all.length }}</b></button>
      <button v-for="c in classes" :key="c.class_id" type="button" class="pv-cls" :class="{ on: sel === c.class_id }" @click="pick(c.class_id)"><span>{{ c.name }}<small>{{ c.school_year }}</small></span><b>{{ countOf(c.class_id) }}</b></button>
      <button type="button" class="pv-cls" :class="{ on: sel === 'none' }" @click="pick('none')"><span>Chưa xếp lớp</span><b>{{ all.filter((p) => p.person_type === 'student' && !p.class_id).length }}</b></button>
      <button type="button" class="pv-cls" :class="{ on: sel === 'staff' }" @click="pick('staff')"><span>Giáo viên / nhân viên</span><b>{{ all.filter((p) => p.person_type === 'staff').length }}</b></button>
      <div v-if="isAdmin" class="pv-add">
        <h3>+ Thêm lớp</h3>
        <div class="row"><input v-model.trim="nc.name" placeholder="Tên lớp, VD: 10A3" style="flex:1;min-width:0"><button class="primary" type="button" :disabled="!nc.name" @click="addClass">Thêm</button></div>
        <p class="error small" v-if="cerr">{{ cerr }}</p>
      </div>
    </aside>

    <section class="panel pv-list">
      <div class="pv-head">
        <h2>{{ title }} <small class="muted">{{ shown.length }} người</small></h2>
        <input v-model="q" placeholder="Tìm tên / mã…" class="pv-q">
        <button v-if="isAdmin" type="button" :class="{ on: picking }" @click="togglePicking">{{ picking ? 'Thôi chọn' : 'Chọn để xóa' }}</button>
        <button v-if="isAdmin" type="button" class="primary" @click="adding = !adding">{{ adding ? 'Đóng' : '+ Thêm người' }}</button>
      </div>
      <div v-if="picking" class="pv-bulk">
        <span><b>{{ checked.size }}</b> người đã chọn</span>
        <a @click="shown.forEach((p) => checked.add(p.person_id))">Chọn tất cả {{ shown.length }} người trong mục</a>
        <a v-if="checked.size" @click="checked.clear()">Bỏ chọn</a>
        <label class="dz-check"><input type="checkbox" v-model="bulkEvents"> Xóa luôn lịch sử lượt vào</label>
        <button type="button" class="danger" :disabled="!checked.size || bulkBusy" @click="bulkDelete">{{ bulkBusy ? 'Đang xóa…' : 'Xóa ' + checked.size + ' người' }}</button>
        <p class="error small" v-if="bulkError" style="width:100%">{{ bulkError }}</p>
      </div>
      <div v-if="adding" class="pv-new row">
        <input v-model.trim="np.code" placeholder="Mã (để trống = tự sinh)" style="width:170px">
        <input v-model.trim="np.full_name" placeholder="Họ tên" style="flex:1;min-width:160px">
        <select v-model="np.person_type"><option value="student">Học sinh</option><option value="staff">Thầy cô / NV</option></select>
        <input v-if="np.person_type === 'staff'" v-model.trim="np.position" placeholder="Chức vụ / bộ môn" style="width:180px">
        <select v-model="np.class_id" v-if="np.person_type === 'student'"><option :value="null">Chưa xếp lớp</option><option v-for="c in classes" :value="c.class_id">{{ c.name }}</option></select>
        <button class="primary" type="button" :disabled="!np.full_name" @click="create">Lưu</button>
        <p class="error small" v-if="error" style="width:100%">{{ error }}</p>
      </div>
      <div class="pv-grid">
        <button v-for="p in shown" :key="p.person_id" type="button" class="pv-card" :class="{ picked: picking && checked.has(p.person_id) }" @click="cardClick(p)">
          <input v-if="picking" type="checkbox" class="pv-tick" :checked="checked.has(p.person_id)" tabindex="-1" aria-hidden="true">
          <span class="pv-av">{{ initial(p.full_name) }}</span>
          <span class="pv-nm"><b>{{ p.full_name }}</b><small>{{ p.code }} · {{ p.person_type === 'staff' ? (p.position || 'Thầy cô / NV') : (p.class_name || 'Chưa xếp lớp') }}</small></span>
          <span class="badge" :class="p.face_count ? 'pass' : 'unknown'">{{ p.face_count ? 'FaceID ' + p.face_count : 'Chưa FaceID' }}</span>
        </button>
        <p v-if="!shown.length" class="muted">Chưa có ai trong mục này.</p>
      </div>
    </section>

    <div v-if="selected" class="sp-backdrop" @click.self="selected = null">
      <div class="sp pv-modal" role="dialog" aria-modal="true">
        <header class="sp-head"><div><h2>Chi tiết hồ sơ</h2></div><button class="sp-x" type="button" aria-label="Đóng" @click="selected = null">✕</button></header>
        <div class="sp-body"><PersonPanel :personId="selected" :classes="classes" :user="user" @changed="load" @deleted="onDeleted" @open="$emit('open', $event)"/></div>
      </div>
    </div>
  </div>`,
  setup(props) {
    const all = ref([]); const classes = ref([]); const q = ref(""); const sel = ref("all"); const selected = ref(null);
    const adding = ref(false); const error = ref(""); const cerr = ref("");
    const picking = ref(false); const checked = reactive(new Set()); const bulkEvents = ref(false); const bulkBusy = ref(false); const bulkError = ref("");
    const nc = reactive({ name: "", school_year: "2026-2027" });
    const np = reactive({ code: "", full_name: "", person_type: "student", class_id: null, position: "" });
    const isAdmin = computed(() => props.user.role === "admin");
    const countOf = (id) => all.value.filter((p) => p.person_type === "student" && p.class_id === id).length;
    const title = computed(() => {
      if (sel.value === "all") return "Tất cả";
      if (sel.value === "none") return "Chưa xếp lớp";
      if (sel.value === "staff") return "Giáo viên / nhân viên";
      const c = classes.value.find((x) => x.class_id === sel.value); return c ? "Lớp " + c.name : "";
    });
    const shown = computed(() => {
      const k = q.value.toLowerCase();
      return all.value.filter((p) => {
        if (sel.value === "staff" ? p.person_type !== "staff" : sel.value === "none" ? !(p.person_type === "student" && !p.class_id) : sel.value !== "all" && p.class_id !== sel.value) return false;
        return !k || p.full_name.toLowerCase().includes(k) || (p.code || "").toLowerCase().includes(k);
      });
    });
    const initial = (n) => (n || "?").trim().split(/\s+/).pop().charAt(0).toUpperCase();
    const load = async () => { all.value = await api("/api/persons?" + qs({ limit: 2000 })); };
    const loadClasses = async () => { classes.value = await api("/api/classes"); };
    const pick = (id) => { sel.value = id; if (typeof id === "number" || /^\d+$/.test(String(id))) np.class_id = id; };
    const addClass = async () => {
      cerr.value = "";
      try { const c = await api("/api/classes", { json: { ...nc } }); nc.name = ""; await loadClasses(); pick(c.class_id); } catch (e) { cerr.value = e.message; }
    };
    const create = async () => {
      error.value = "";
      try {
        const body = { ...np, position: np.person_type === "staff" ? np.position || null : null };
        if (!body.code) body.code = (await api("/api/faceid/next-code?" + qs({ prefix: np.person_type === "staff" ? "GV" : "HS" }))).code;
        const p = await api("/api/persons", { json: body });
        np.code = ""; np.full_name = ""; np.position = ""; adding.value = false; await load(); selected.value = p.person_id;
      } catch (e) { error.value = e.message; }
    };
    const togglePicking = () => { picking.value = !picking.value; checked.clear(); bulkError.value = ""; };
    const cardClick = (p) => {
      if (!picking.value) { selected.value = p.person_id; return; }
      if (checked.has(p.person_id)) checked.delete(p.person_id); else checked.add(p.person_id);
    };
    const onDeleted = async () => { selected.value = null; await load(); };
    const bulkDelete = async () => {
      const ids = [...checked];
      const names = all.value.filter((p) => checked.has(p.person_id)).map((p) => p.full_name);
      const list = names.slice(0, 8).join(", ") + (names.length > 8 ? ` và ${names.length - 8} người khác` : "");
      if (!confirm(`Xóa vĩnh viễn ${ids.length} người khỏi CSDL (${list})?\n\nToàn bộ ảnh và dữ liệu khuôn mặt, xe, điểm danh của họ sẽ bị xóa` + (bulkEvents.value ? ", kèm lịch sử lượt vào và ảnh bằng chứng." : "; lượt vào cũ được giữ nhưng gỡ tên.") + "\nKhông hoàn tác được.")) return;
      const typed = prompt(`Gõ số người cần xóa (${ids.length}) để xác nhận:`);
      if (typed === null || typed.trim() !== String(ids.length)) return;
      bulkError.value = ""; bulkBusy.value = true;
      try {
        const r = await api("/api/persons/delete", { json: { person_ids: ids, delete_events: bulkEvents.value } });
        alert(`Đã xóa ${r.deleted} người: ${r.faces || 0} ảnh khuôn mặt, ${r.vehicles || 0} xe` + (r.events_deleted ? `, ${r.events_deleted} lượt vào` : r.events_unlinked ? `; ${r.events_unlinked} lượt vào được gỡ tên` : "") + ".");
        checked.clear(); picking.value = false; await load();
      } catch (e) { bulkError.value = e.message; }
      finally { bulkBusy.value = false; }
    };
    window.addEventListener("keydown", (ev) => { if (ev.key === "Escape") selected.value = null; });
    onMounted(async () => { await loadClasses(); await load(); });
    return { all, classes, q, sel, selected, adding, error, cerr, nc, np, isAdmin, countOf, title, shown, initial, load, pick, addClass, create,
      picking, checked, bulkEvents, bulkBusy, bulkError, togglePicking, cardClick, onDeleted, bulkDelete };
  },
};

// ---------------------------------------------------------------- FaceID: dữ liệu khuôn mặt học sinh

// Một lượt chưa nhận diện tại chốt: chọn học sinh -> đăng ký FaceID từ chính ảnh chụp tại chốt
const UnknownFaceCard = {
  props: ["ev"],
  emits: ["enrolled", "open", "skip"],
  components: { PersonPicker },
  template: `<div class="uf" :class="{ done: done }">
    <button type="button" class="uf-img" @click="$emit('open', ev.event_id)" title="Xem chi tiết lượt">
      <img :src="'/api/events/' + ev.event_id + '/evidence/face_crop'" alt="" loading="lazy"></button>
    <div class="uf-meta">{{ fmtDateTime(ev.occurred_at) }}<span v-if="rider"> · {{ rider }}</span></div>
    <template v-if="!done">
      <PersonPicker v-model="who" personType=""/>
      <div class="uf-act">
        <button class="primary" type="button" :disabled="!who || busy" @click="enroll">{{ busy ? 'Đang đăng ký…' : 'Đăng ký FaceID' }}</button>
        <button type="button" class="uf-skip" @click="$emit('skip', ev.event_id)" title="Ẩn lượt này">Bỏ qua</button>
      </div>
      <p v-if="error" class="uf-err">{{ error }}</p>
    </template>
    <p v-else class="uf-ok">✓ Đã đăng ký cho <b>{{ done }}</b></p>
  </div>`,
  setup(props, { emit }) {
    const who = ref(null); const busy = ref(false); const error = ref(""); const done = ref("");
    const lane = (props.ev.observations || {}).lane || {};
    const rider = lane.riders > 1 ? `người ${(lane.rider || 0) + 1}/${lane.riders}` : "";
    const enroll = async () => {
      busy.value = true; error.value = "";
      try {
        await api(`/api/events/${props.ev.event_id}/enroll`, { json: { person_id: who.value.person_id } });
        done.value = who.value.full_name + (who.value.class_name ? " · " + who.value.class_name : "");
        emit("enrolled");
      } catch (e) { error.value = e.message; }
      busy.value = false;
    };
    return { who, busy, error, done, rider, enroll, fmtDateTime };
  },
};

// Một nhóm khuôn mặt = một người xuất hiện trong video: gõ tên + chọn lớp để đăng ký cả nhóm
const ClusterCard = {
  props: ["cluster", "classes"],
  emits: ["done", "skip", "open"],
  components: { PersonPicker },
  template: `<div class="cc" :class="{ done: result }">
    <div class="cc-imgs">
      <button type="button" class="cc-main" @click="$emit('open', cluster.best[0])"><img :src="img(cluster.best[0])" alt="" loading="lazy"></button>
      <div class="cc-thumbs"><img v-for="id in cluster.best.slice(1, 4)" :key="id" :src="img(id)" alt="" loading="lazy" @click="$emit('open', id)"></div>
    </div>
    <div class="cc-meta"><b>{{ cluster.size }} lượt</b><span>{{ fmtDateTime(cluster.last_seen) }}</span></div>
    <template v-if="!result">
      <div v-if="!useExisting" class="cc-form">
        <input v-model.trim="name" placeholder="Họ và tên" @keyup.enter="enroll">
        <select v-model="classId"><option :value="null">Chọn lớp</option><option value="staff">👩‍🏫 Thầy cô / nhân viên</option><option v-for="c in classes" :key="c.class_id" :value="c.class_id">{{ c.name }}</option></select>
      </div>
      <PersonPicker v-else v-model="existing" personType=""/>
      <div class="cc-act">
        <button class="primary" type="button" :disabled="!ready || busy" @click="enroll">{{ busy ? 'Đang đăng ký…' : 'Đăng ký FaceID' }}</button>
        <button type="button" class="cc-skip" @click="$emit('skip', cluster.id)" title="Ẩn nhóm này">Bỏ qua</button>
      </div>
      <a class="cc-switch" @click="useExisting = !useExisting; existing = null">{{ useExisting ? '← Người mới' : 'Đã có trong CSDL?' }}</a>
      <p v-if="error" class="cc-err">{{ error }}</p>
    </template>
    <p v-else class="cc-ok">✓ <b>{{ result.name }}</b><small> · {{ result.images }} ảnh FaceID · {{ result.assigned }} lượt được gán</small></p>
  </div>`,
  setup(props, { emit }) {
    const name = ref(""); const classId = ref(null); const busy = ref(false); const error = ref(""); const result = ref(null);
    const useExisting = ref(false); const existing = ref(null);
    const ready = computed(() => (useExisting.value ? !!existing.value : name.value && classId.value));
    const img = (id) => `/api/events/${id}/evidence/face_crop`;
    const enroll = async () => {
      if (!ready.value) return;
      busy.value = true; error.value = "";
      try {
        const body = { event_ids: props.cluster.event_ids };
        if (useExisting.value) body.person_id = existing.value.person_id;
        else if (classId.value === "staff") { body.full_name = name.value; body.person_type = "staff"; }  // thầy cô: không cần lớp
        else { body.full_name = name.value; body.class_id = classId.value; }
        const r = await api("/api/faceid/clusters/enroll", { json: body });
        result.value = { name: useExisting.value ? existing.value.full_name : name.value, images: r.images, assigned: r.assigned };
        emit("done");
      } catch (e) { error.value = e.message; }
      busy.value = false;
    };
    return { name, classId, busy, error, result, useExisting, existing, ready, img, enroll, fmtDateTime };
  },
};

const FaceIdView = {
  props: ["user", "lastMessage"],
  emits: ["open"],
  components: { UnknownFaceCard, ClusterCard, FaceEnroll },
  template: `<div class="fid">
    <div class="fid-kpis">
      <a class="fid-kpi fid-go" href="#enroll"><span>Chương trình đăng ký</span><b>+ Đăng ký FaceID</b><small class="fid-sub">Nhập thông tin · chụp khuôn mặt · quẹt thử</small></a>
      <div class="fid-kpi"><span>Học sinh · GV/NV</span><b>{{ s.students }}<small> · {{ s.staff }}</small></b></div>
      <div class="fid-kpi k-ok"><span>Đã đăng ký FaceID</span><b>{{ s.with_face }}<small> / {{ s.people }}</small></b>
        <i class="fid-bar"><i :style="{ width: pct + '%' }"></i></i></div>
      <div class="fid-kpi k-warn"><span>Chưa đăng ký</span><b>{{ Math.max(0, s.people - s.with_face) }}</b></div>
      <div class="fid-kpi"><span>Ảnh khuôn mặt</span><b>{{ s.faces }}<small> · {{ s.gate_faces }} chụp tại trạm</small></b></div>
      <div class="fid-kpi" :class="syncTone"><span>Đồng bộ xuống trạm</span><b>{{ syncText }}</b><small class="fid-sub">Dữ liệu phiên bản {{ s.gallery_version }}</small></div>
    </div>

    <div class="fid-grid">
      <section class="panel">
        <h2>Khuôn mặt trong video <small class="muted">mỗi thẻ là một người — gõ tên, chọn lớp để đăng ký FaceID</small></h2>
        <div class="row" style="margin-bottom:10px">
          <select v-model="days" @change="loadClusters"><option :value="1">Hôm nay</option><option :value="7">7 ngày</option><option :value="30">30 ngày</option><option :value="365">Tất cả</option></select>
          <span class="muted small" v-if="!loadingClusters">{{ visibleClusters.length }} người chưa đăng ký<template v-if="unusable"> · {{ unusable }} ảnh quá mờ / quay ngang không dùng được</template></span>
          <span class="muted small" v-else>Đang nhận dạng và gom khuôn mặt…</span>
        </div>
        <div v-if="loadingClusters" class="fid-empty"><span class="mv-scan big"></span></div>
        <div v-else-if="!visibleClusters.length" class="muted fid-empty">Không còn khuôn mặt nào chờ đăng ký. Phát video ở trang Giám sát để thu thêm.</div>
        <div class="cc-grid">
          <ClusterCard v-for="c in visibleClusters.slice(0, shown)" :key="c.id + '-' + c.event_ids[0]" :cluster="c" :classes="classes" @done="onClusterDone" @skip="skipCluster" @open="$emit('open', $event)"/>
        </div>
        <div v-if="visibleClusters.length > shown" class="fid-more"><button type="button" @click="shown += 24">Xem thêm ({{ visibleClusters.length - shown }} người)</button></div>
      </section>

      <div class="fid-side">
        <section class="panel">
          <h2>Nhập danh sách học sinh / thầy cô</h2>
          <p class="muted small">File Excel (.xlsx) hoặc .csv, dòng đầu là tiêu đề: <b>Mã, Họ tên, Loại, Lớp, Năm học, Chức vụ</b>. Cột <b>Loại</b> ghi “Giáo viên” / “GV” / “Nhân viên” cho thầy cô (không cần lớp, luôn hợp lệ khi qua cổng), để trống = học sinh. Người đã có (trùng mã) được cập nhật; lớp chưa có được tạo tự động.
            <a href="/api/faceid/roster-template">Tải file mẫu</a></p>
          <div class="row">
            <label>Năm học mặc định<input v-model="year" style="width:120px"></label>
            <label class="fid-file">Chọn file<input type="file" accept=".xlsx,.xlsm,.csv" @change="importRoster"></label>
          </div>
          <p v-if="roster" class="ok small">Đã nhập {{ roster.total }} dòng: thêm {{ roster.created }}, cập nhật {{ roster.updated }}<template v-if="roster.new_classes.length">; tạo lớp {{ roster.new_classes.join(', ') }}</template>.</p>
          <p v-if="rosterErr" class="error small">{{ rosterErr }}</p>
        </section>

        <section class="panel">
          <h2>Nhập ảnh FaceID hàng loạt</h2>
          <p class="muted small">File ZIP, mỗi người (học sinh hoặc thầy cô) 3–5 ảnh nhìn thẳng. Đặt <b>thư mục theo mã</b> (HS001/anh1.jpg) hoặc <b>tên ảnh bắt đầu bằng mã</b> (HS001_1.jpg).</p>
          <label class="fid-file">{{ zipBusy ? 'Đang xử lý…' : 'Chọn file ZIP' }}<input type="file" accept=".zip" :disabled="zipBusy" @change="importZip"></label>
          <template v-if="zip">
            <p class="ok small">Đăng ký {{ zip.accepted }} ảnh, loại {{ zip.rejected }} ảnh.</p>
            <table class="fid-tbl"><thead><tr><th>Mã</th><th>Họ tên</th><th>Đạt</th><th>Loại</th></tr></thead>
              <tbody><tr v-for="r in zip.people" :key="r.code" :title="r.issues.join('; ')"><td>{{ r.code }}</td><td>{{ r.full_name || '—' }}</td>
                <td class="ok">{{ r.accepted }}</td><td :class="r.rejected ? 'error' : ''">{{ r.rejected }}</td></tr></tbody></table>
          </template>
          <p v-if="zipErr" class="error small">{{ zipErr }}</p>
        </section>

        <section class="panel">
          <h2>Chưa có FaceID <small class="muted">{{ missing.length }}</small></h2>
          <div class="row" style="margin-bottom:8px">
            <select v-model="classId" @change="loadMissing"><option value="">Mọi lớp</option><option v-for="c in classes" :key="c.class_id" :value="c.class_id">{{ c.name }} ({{ c.school_year }})</option></select>
          </div>
          <ul class="fid-missing">
            <li v-for="p in missing" :key="p.person_id"><span><b>{{ p.full_name }}</b> <small class="muted">{{ p.code }} · {{ p.person_type === 'staff' ? (p.position || 'Thầy cô / NV') : (p.class_name || '—') }}</small></span>
              <button type="button" @click="enrollFor = p">Đăng ký</button></li>
            <li v-if="!missing.length" class="muted">Tất cả đã có FaceID</li>
          </ul>
        </section>
      </div>
    </div>

    <div v-if="enrollFor" class="sp-backdrop" @click.self="closeEnroll">
      <div class="sp fid-modal" role="dialog" aria-modal="true">
        <header class="sp-head"><div><h2>Đăng ký FaceID</h2><p>{{ enrollFor.full_name }} · {{ enrollFor.code }} · {{ enrollFor.person_type === 'staff' ? (enrollFor.position || 'Thầy cô / NV') : (enrollFor.class_name || '') }}</p></div>
          <button class="sp-x" type="button" aria-label="Đóng" @click="closeEnroll">✕</button></header>
        <div class="sp-body"><FaceEnroll :person="enrollFor" @done="onEnrolled"/></div>
      </div>
    </div>
  </div>`,
  setup(props) {
    const s = reactive({ students: 0, staff: 0, people: 0, with_face: 0, faces: 0, gate_faces: 0, gallery_version: 0, stations: [] });
    const unknown = ref([]); const days = ref(30); const hidden = new Set(); const shown = ref(24);
    const clusters = ref([]); const unusable = ref(0); const loadingClusters = ref(false);
    const visibleClusters = computed(() => clusters.value.filter((c) => !hidden.has("c" + c.event_ids[0])));
    const loadClusters = async () => {
      loadingClusters.value = true;
      try { const r = await api("/api/faceid/clusters?days=" + days.value); clusters.value = r.clusters; unusable.value = r.unusable; shown.value = 24; } catch (_) { clusters.value = []; }
      loadingClusters.value = false;
    };
    const skipCluster = (id) => { const c = clusters.value.find((x) => x.id === id); if (c) hidden.add("c" + c.event_ids[0]); clusters.value = [...clusters.value]; };
    const onClusterDone = () => { loadSummary(); };
    const year = ref("2026-2027"); const roster = ref(null); const rosterErr = ref("");
    const zip = ref(null); const zipErr = ref(""); const zipBusy = ref(false);
    const missing = ref([]); const classes = ref([]); const classId = ref(""); const enrollFor = ref(null);
    const pct = computed(() => (s.people ? Math.round((s.with_face / s.people) * 100) : 0));
    const online = computed(() => s.stations.filter((x) => x.online));
    const syncTone = computed(() => (!online.value.length ? "k-off" : online.value.every((x) => x.synced) ? "k-ok" : "k-warn"));
    const syncText = computed(() => {
      if (!online.value.length) return "Không có trạm chạy";
      const n = online.value.filter((x) => x.synced).length;
      return n === online.value.length ? `✓ ${n}/${online.value.length} trạm` : `Đang đồng bộ ${n}/${online.value.length}`;
    });
    const loadSummary = async () => { try { Object.assign(s, await api("/api/faceid/summary")); } catch (_) { /* bỏ qua */ } loadMissing(); };
    const loadUnknown = async () => {
      const from = new Date(); from.setDate(from.getDate() - (days.value - 1));
      const r = await api("/api/events?" + qs({ day: from.toLocaleDateString("sv-SE"), date_to: todayStr(), face_status: "unknown", limit: 300 }));
      unknown.value = r.items.filter((e) => e.evidence && e.evidence.face_crop && !hidden.has(e.event_id));
      shown.value = 24;
    };
    const loadMissing = async () => { missing.value = await api("/api/persons?" + qs({ face: "no", active: true, class_id: classId.value, limit: 500 })); };
    const skip = (id) => { hidden.add(id); unknown.value = unknown.value.filter((e) => e.event_id !== id); };
    const upload = (url, file) => { const fd = new FormData(); fd.append("file", file); return api(url, { method: "POST", body: fd }); };
    const importRoster = async (ev) => {
      const f = ev.target.files[0]; if (!f) return;
      roster.value = null; rosterErr.value = "";
      try { roster.value = await upload("/api/persons/import?" + qs({ school_year: year.value }), f); classes.value = await api("/api/classes"); loadSummary(); }
      catch (e) { rosterErr.value = e.message; }
      ev.target.value = "";
    };
    const importZip = async (ev) => {
      const f = ev.target.files[0]; if (!f) return;
      zip.value = null; zipErr.value = ""; zipBusy.value = true;
      try { zip.value = await upload("/api/faces/import-zip", f); loadSummary(); } catch (e) { zipErr.value = e.message; }
      zipBusy.value = false; ev.target.value = "";
    };
    const onEnrolled = () => { loadSummary(); };
    const closeEnroll = () => { enrollFor.value = null; loadSummary(); };
    watch(() => props.lastMessage, (m) => {
      if (!m) return;
      if (m.type === "gateway") {  // nhịp tín hiệu của trạm (~2 giây/lần): cập nhật tại chỗ, không gọi lại API
        const st = s.stations.find((x) => x.gateway_id === m.data.gateway_id);
        if (st) { st.online = true; st.gallery_version = m.data.gallery_version; st.synced = m.data.gallery_version === s.gallery_version; }
        else loadSummary();
      }
    });
    onMounted(async () => { classes.value = await api("/api/classes"); loadSummary(); loadClusters(); });
    return { s, unknown, clusters, visibleClusters, unusable, loadingClusters, loadClusters, skipCluster, onClusterDone, shown, days, year, roster, rosterErr, zip, zipErr, zipBusy, missing, classes, classId, enrollFor, pct, syncTone, syncText,
      loadSummary, loadUnknown, loadMissing, skip, importRoster, importZip, onEnrolled, closeEnroll };
  },
};

// ---------------------------------------------------------------- Chương trình đăng ký FaceID (3 bước)

// Các góc mặt cần chụp: yaw (quay ngang) và pitch (ngẩng/cúi) ước lượng từ 5 điểm mốc khuôn mặt
const POSES = [
  { id: "front", label: "Nhìn thẳng", hint: "Nhìn thẳng vào camera", test: (m) => Math.abs(m.yaw) < 0.12 && m.pitch > 0.4 && m.pitch < 0.66 },
  { id: "left", label: "Quay nhẹ một bên", hint: "Quay mặt nhẹ sang trái", test: (m) => m.yaw <= -0.13 },
  { id: "right", label: "Quay nhẹ bên kia", hint: "Quay mặt nhẹ sang phải", test: (m) => m.yaw >= 0.13 },
  { id: "up", label: "Ngẩng nhẹ", hint: "Ngẩng đầu lên một chút", test: (m) => m.pitch <= 0.42 && Math.abs(m.yaw) < 0.2 },
  { id: "down", label: "Cúi nhẹ", hint: "Cúi đầu xuống một chút", test: (m) => m.pitch >= 0.62 && Math.abs(m.yaw) < 0.2 },
];
const EXTRA_POSES = [
  { id: "helmet", label: "Đội mũ bảo hiểm", hint: "Đội mũ bảo hiểm, nhìn thẳng", test: (m) => Math.abs(m.yaw) < 0.2 },
  { id: "mask", label: "Đeo khẩu trang", hint: "Đeo khẩu trang, nhìn thẳng", test: (m) => Math.abs(m.yaw) < 0.2 },
];

const EnrollStation = {
  props: ["user", "lastMessage"],
  components: { PersonPicker },
  template: `<div class="en">
    <ol class="en-steps">
      <li v-for="(t, i) in [isStaff ? 'Thông tin thầy cô' : 'Thông tin học sinh', 'Chụp khuôn mặt', 'Lưu & quẹt thử']" :key="i" :class="{ on: step === i + 1, done: step > i + 1 }">
        <span>{{ step > i + 1 ? '✓' : i + 1 }}</span>{{ t }}</li>
    </ol>

    <!-- Bước 1 -->
    <section v-if="step === 1" class="panel en-card">
      <div class="en-mode">
        <button type="button" :class="{ on: !isStaff }" @click="setType('student')">🎒 Học sinh</button>
        <button type="button" :class="{ on: isStaff }" @click="setType('staff')">👩‍🏫 Thầy cô / nhân viên</button>
      </div>
      <p v-if="isStaff" class="small ok">Thầy cô / nhân viên được nhận diện khuôn mặt sẽ luôn được ghi nhận <b>hợp lệ</b> khi qua cổng (không xét mũ bảo hiểm, phương tiện, đồng phục) và loa đọc lời chào thầy cô.</p>
      <div class="en-mode">
        <button type="button" :class="{ on: mode === 'new' }" @click="mode = 'new'; existing = null">{{ who }} mới</button>
        <button type="button" :class="{ on: mode === 'old' }" @click="mode = 'old'">{{ who }} đã có trong CSDL</button>
      </div>
      <div v-if="mode === 'old'" class="en-pick">
        <label>Tìm theo tên hoặc mã<PersonPicker v-model="existing" :personType="f.person_type"/></label>
        <p class="muted small" v-if="existing">Đã chọn — sửa thông tin bên dưới nếu cần, ảnh mới sẽ được thêm vào FaceID hiện có ({{ existing.face_count }} ảnh).</p>
      </div>
      <div class="en-form" v-if="mode === 'new' || existing">
        <label>Họ và tên *<input v-model.trim="f.full_name" :placeholder="isStaff ? 'Lê Thị Hoa' : 'Nguyễn Văn An'"></label>
        <label v-if="isStaff">Chức vụ / bộ môn<input v-model.trim="f.position" placeholder="VD: Giáo viên Toán, Bảo vệ, Ban giám hiệu"></label>
        <label v-if="!isStaff">Lớp *<span class="en-inline">
          <select v-model="f.class_id"><option :value="null">— Chọn lớp —</option><option v-for="c in classes" :key="c.class_id" :value="c.class_id">{{ c.name }} ({{ c.school_year }})</option></select>
          <button type="button" @click="newClass = !newClass">+ Lớp mới</button></span></label>
        <label>Ngày sinh<input type="date" v-model="f.birth_date"></label>
        <label v-if="newClass && !isStaff" class="wide">Thêm lớp mới<span class="en-inline"><input v-model.trim="nc.name" placeholder="Tên lớp, VD: 10A3" style="max-width:200px"><input v-model.trim="nc.year" style="max-width:140px"><button type="button" class="primary" @click="addClass">Thêm lớp</button></span></label>
      </div>
      <p class="error" v-if="error">{{ error }}</p>
      <div class="en-foot"><button class="primary big" type="button" :disabled="!canNext1" @click="toStep2">Tiếp tục: chụp khuôn mặt →</button></div>
    </section>

    <!-- Bước 2 -->
    <section v-if="step === 2" class="en-cap">
      <div class="panel en-cam">
        <div class="en-mode en-src">
          <button type="button" :class="{ on: src === 'cam' }" @click="src = 'cam'; startCam()">📷 Quét bằng camera</button>
          <button type="button" :class="{ on: src === 'file' }" @click="src = 'file'">🖼 Tải tệp ảnh</button>
        </div>
        <label v-if="src === 'file'" class="en-drop" @dragover.prevent @drop.prevent="onDrop">
          <input type="file" accept="image/*" multiple @change="onFiles" hidden>
          <b>Kéo thả ảnh khuôn mặt vào đây hoặc bấm để chọn</b><small>Chọn 3–5 ảnh rõ mặt, chụp ở nhiều góc · JPG, PNG</small>
        </label>
        <div class="en-video" v-show="src === 'cam'">
          <video ref="video" autoplay playsinline muted></video>
          <svg class="en-oval" viewBox="0 0 100 100" preserveAspectRatio="none"><ellipse cx="50" cy="47" rx="19" ry="33" :class="feedback.tone"/></svg>
          <div class="en-say" :class="feedback.tone">{{ feedback.text }}</div>
          <div v-if="flash" class="en-flash"></div>
          <div v-if="!stream" class="en-nocam"><b>Chưa bật camera</b><small>{{ camError || 'Bấm “Bật camera” và cho phép trình duyệt dùng webcam' }}</small></div>
        </div>
        <div class="en-camtools" v-show="src === 'cam'">
          <button v-if="!stream" class="primary" type="button" @click="startCam">Bật camera</button>
          <template v-else>
            <button type="button" :class="auto ? 'primary' : ''" @click="auto = !auto">{{ auto ? '⏸ Tạm dừng tự chụp' : '▶ Tự chụp theo hướng dẫn' }}</button>
            <button type="button" @click="manual">📸 Chụp tay</button>
          </template>
        </div>
      </div>
      <aside class="panel en-side">
        <h3>{{ f.full_name }} <small class="muted">{{ profileLine }}<template v-if="f.birth_date"> · {{ f.birth_date.split('-').reverse().join('/') }}</template></small></h3>
        <ul class="en-poses" v-show="src === 'cam'">
          <li v-for="(p, i) in poses" :key="p.id" :class="{ cur: i === target && !p.shot, done: !!p.shot }" @click="target = i">
            <span class="en-thumb"><img v-if="p.shot" :src="p.shot.url" alt=""><i v-else>{{ i + 1 }}</i></span>
            <span class="en-pl"><b>{{ p.label }}</b><small>{{ p.shot ? 'Đạt · điểm ' + p.shot.score : p.hint }}</small></span>
            <button v-if="p.shot" type="button" class="en-x" @click.stop="p.shot = null; target = i" title="Chụp lại">↺</button>
          </li>
        </ul>
        <label class="en-extra" v-show="src === 'cam'"><input type="checkbox" v-model="useExtra"> Chụp thêm khi đội mũ bảo hiểm / đeo khẩu trang (giống lúc qua cổng)</label>
        <div v-if="uploads.length" class="en-ups"><b>Ảnh tải lên ({{ uploads.filter(u => u.ok).length }} đạt)</b>
          <span v-for="(u, i) in uploads" :key="i" class="en-up" :class="u.ok ? 'ok' : 'bad'" :title="u.issues.join('; ')"><img :src="u.url" alt=""></span></div>
        <p class="muted small">{{ shotCount + uploads.filter(u => u.ok).length }} ảnh đạt · cần tối thiểu 3 ảnh</p>
        <div class="en-foot">
          <button type="button" @click="step = 1">← Quay lại</button>
          <button class="primary big" type="button" :disabled="shotCount + uploads.filter(u => u.ok).length < 3" @click="save">Lưu vào CSDL →</button>
        </div>
      </aside>
    </section>

    <!-- Bước 3 -->
    <section v-if="step === 3" class="en-done">
      <div class="panel en-card">
        <div v-if="saving" class="en-wait"><span class="mv-scan big"></span><b>Đang lưu hồ sơ và tính FaceID…</b></div>
        <template v-else>
          <div class="en-result" :class="saved.accepted ? 'ok' : 'bad'">
            <span class="en-big">{{ saved.accepted ? '✓' : '!' }}</span>
            <div><b>{{ saved.accepted ? 'Đã đăng ký FaceID' : 'Chưa lưu được ảnh nào' }}</b>
              <p>{{ f.full_name }} · {{ profileLine }}<template v-if="f.birth_date"> · {{ f.birth_date.split('-').reverse().join('/') }}</template> · mã {{ f.code }}</p>
              <p class="small">{{ saved.accepted }} ảnh đạt được lưu<span v-if="saved.rejected">, {{ saved.rejected }} ảnh bị loại</span> · dữ liệu phiên bản {{ saved.version }}</p></div>
          </div>
          <p class="small en-sync" :class="synced ? 'ok' : ''">{{ synced ? '✓ Trạm nhận diện đã cập nhật – ' + (isStaff ? 'thầy cô sẽ được nhận ra và luôn hợp lệ' : 'học sinh sẽ được nhận ra') + ' khi qua cổng' : 'Đang đồng bộ xuống trạm nhận diện…' }}</p>
          <div class="en-foot"><button type="button" @click="step = 2">← Chụp thêm</button><button class="primary big" type="button" @click="reset">Đăng ký người tiếp theo</button></div>
        </template>
      </div>
      <div class="panel en-cam" v-if="!saving">
        <h3>Quẹt mặt thử</h3>
        <div class="en-video small">
          <video ref="video" autoplay playsinline muted></video>
          <div class="en-id" :class="idr.tone">{{ idr.text }}</div>
        </div>
        <p class="muted small">Đưa mặt vào camera: hệ thống so với toàn bộ FaceID trong CSDL bằng cùng ngưỡng với trạm ({{ idr.thr || '—' }}).</p>
      </div>
    </section>
  </div>`,
  setup(props) {
    const step = ref(1); const mode = ref("new"); const existing = ref(null); const error = ref("");
    const blank = (person_type = "student") => ({ code: "", full_name: "", class_id: null, birth_date: null, person_type, position: "" });
    const f = reactive(blank());
    const classes = ref([]); const newClass = ref(false); const nc = reactive({ name: "", year: "2026-2027" });
    const video = ref(null); const stream = ref(null); const camError = ref(""); const auto = ref(true); const flash = ref(false);
    const useExtra = ref(false);
    const poses = ref(POSES.map((p) => ({ ...p, shot: null })));
    const target = ref(0); const uploads = ref([]);
    const feedback = reactive({ text: "Đưa khuôn mặt vào khung", tone: "idle" });
    const saving = ref(false); const saved = reactive({ accepted: 0, rejected: 0, version: 0, personId: null });
    const synced = ref(false); const idr = reactive({ text: "Đang chờ khuôn mặt…", tone: "idle", thr: null });
    const className = computed(() => (classes.value.find((c) => c.class_id === f.class_id) || {}).name || "—");
    const isStaff = computed(() => f.person_type === "staff");
    const who = computed(() => (isStaff.value ? "Thầy cô" : "Học sinh"));
    const profileLine = computed(() => (isStaff.value ? "Thầy cô / NV" + (f.position ? " · " + f.position : "") : "Lớp " + className.value));
    // Thầy cô / nhân viên không cần lớp
    const canNext1 = computed(() => f.full_name && (isStaff.value || f.class_id) && (mode.value === "new" || existing.value));
    const setType = (t) => { if (f.person_type === t) return; existing.value = null; Object.assign(f, blank(t)); newClass.value = false; };
    const shotCount = computed(() => poses.value.filter((p) => p.shot).length);
    watch(useExtra, (on) => {
      const base = poses.value.filter((p) => !EXTRA_POSES.some((e) => e.id === p.id));
      poses.value = on ? [...base, ...EXTRA_POSES.map((p) => ({ ...p, shot: null }))] : base;
    });
    watch(existing, async (p) => {
      if (!p) return;
      const full = await api(`/api/persons/${p.person_id}`);
      Object.assign(f, blank(), Object.fromEntries(Object.keys(blank()).map((k) => [k, full[k] ?? blank()[k]])));
    });

    const addClass = async () => {
      error.value = "";
      try { const c = await api("/api/classes", { json: { name: nc.name, school_year: nc.year } }); classes.value = await api("/api/classes"); f.class_id = c.class_id; newClass.value = false; nc.name = ""; }
      catch (e) { error.value = e.message; }
    };

    // ---- camera + tự chụp
    let timer = null; let busy = false; let idTimer = null;
    const startCam = async () => {
      camError.value = "";
      try {
        stream.value = await navigator.mediaDevices.getUserMedia({ video: { width: 1280, height: 720, facingMode: "user" }, audio: false });
        await nextTick(); if (video.value) video.value.srcObject = stream.value;
      } catch (e) { camError.value = "Không mở được camera: " + e.message; }
    };
    const stopCam = () => { if (stream.value) stream.value.getTracks().forEach((t) => t.stop()); stream.value = null; };
    const grab = () => new Promise((res) => {
      const v = video.value; if (!v || !v.videoWidth) return res(null);
      const c = document.createElement("canvas"); c.width = v.videoWidth; c.height = v.videoHeight;
      c.getContext("2d").drawImage(v, 0, 0); c.toBlob((b) => res(b), "image/jpeg", 0.92);
    });
    const check = async (blob) => { const fd = new FormData(); fd.append("file", blob, "cap.jpg"); return api("/api/faces/check", { method: "POST", body: fd }); };
    const store = (i, blob, r) => {
      poses.value[i].shot = { blob, url: URL.createObjectURL(blob), score: r.score };
      flash.value = true; setTimeout(() => (flash.value = false), 180);
      if (typeof chime === "function") chime("pass");
      const next = poses.value.findIndex((p) => !p.shot);
      target.value = next < 0 ? i : next;
    };
    const tick = async () => {
      if (busy || !stream.value || step.value !== 2) return;
      busy = true;
      try {
        const blob = await grab(); if (!blob) return;
        const r = await check(blob);
        const cur = poses.value[target.value];
        if (!r.bbox) { Object.assign(feedback, { text: "Không thấy khuôn mặt – đưa mặt vào khung", tone: "bad" }); return; }
        const m = r.metrics || {};
        const extra = EXTRA_POSES.some((e) => e.id === cur.id);
        const okQuality = r.ok || (extra && (r.score || 0) >= 0.5);  // đội mũ / khẩu trang: nới chất lượng
        if (!okQuality) { Object.assign(feedback, { text: r.issues[0] || "Ảnh chưa đạt", tone: "bad" }); return; }
        if (cur.shot) { Object.assign(feedback, { text: shotCount.value === poses.value.length ? "Đã đủ các góc – bấm “Lưu vào CSDL”" : "Chọn góc còn thiếu", tone: "ok" }); return; }
        if (auto.value && cur.test(m)) { store(target.value, blob, r); Object.assign(feedback, { text: "✓ " + cur.label, tone: "ok" }); }
        else Object.assign(feedback, { text: cur.hint, tone: "warn" });
      } catch (e) { Object.assign(feedback, { text: e.message, tone: "bad" }); }
      finally { busy = false; }
    };
    const manual = async () => {
      const blob = await grab(); if (!blob) return;
      const r = await check(blob);
      if (r.ok) store(target.value, blob, r); else Object.assign(feedback, { text: r.issues[0] || "Ảnh chưa đạt", tone: "bad" });
    };
    const onDrop = (e) => onFiles({ target: { files: e.dataTransfer.files, value: "" } });
    const onFiles = async (e) => {
      for (const file of [...e.target.files]) {
        const u = { blob: file, url: URL.createObjectURL(file), ok: false, issues: ["Đang kiểm tra…"] };
        uploads.value.push(u);
        try { const r = await check(file); u.ok = r.ok; u.issues = r.issues; } catch (err) { u.issues = [err.message]; }
        uploads.value = [...uploads.value];
      }
      e.target.value = "";
    };
    const src = ref("cam");
    const toStep2 = async () => { error.value = ""; step.value = 2; await nextTick(); if (src.value !== "cam") return; if (!stream.value) await startCam(); else video.value.srcObject = stream.value; };

    // ---- lưu
    const save = async () => {
      step.value = 3; saving.value = true; synced.value = false;
      try {
        let pid = existing.value ? existing.value.person_id : null;
        const staff = isStaff.value;
        const body = { full_name: f.full_name, person_type: f.person_type, class_id: staff ? null : f.class_id,
          position: staff ? f.position || null : null, birth_date: f.birth_date || null };
        if (pid) await api(`/api/persons/${pid}`, { method: "PATCH", json: body });
        else {
          // Mã do hệ thống tự cấp (khóa trong CSDL): HS2026xxx cho học sinh, GV2026xxx cho thầy cô / nhân viên
          f.code = (await api("/api/faceid/next-code?" + qs({ prefix: (staff ? "GV" : "HS") + new Date().getFullYear() }))).code;
          pid = (await api("/api/persons", { json: { ...body, code: f.code } })).person_id;
        }
        const fd = new FormData();
        poses.value.filter((p) => p.shot).forEach((p) => fd.append("files", p.shot.blob, p.id + ".jpg"));
        uploads.value.filter((u) => u.ok).forEach((u, i) => fd.append("files", u.blob, "upload" + i + ".jpg"));
        const r = await api(`/api/persons/${pid}/faces`, { method: "POST", body: fd });
        Object.assign(saved, { accepted: r.results.filter((x) => x.accepted).length, rejected: r.results.filter((x) => !x.accepted).length, version: r.gallery_version, personId: pid });
        existing.value = { person_id: pid, full_name: f.full_name, code: f.code, face_count: saved.accepted };
        mode.value = "old";
      } catch (e) { error.value = e.message; step.value = 1; alert("Không lưu được: " + e.message); }
      saving.value = false;
      await nextTick(); if (video.value && stream.value) video.value.srcObject = stream.value;
      pollSync(); identifyLoop();
    };
    let syncTimer = null;
    const pollSync = async () => {
      clearTimeout(syncTimer);
      try {
        const s = await api("/api/faceid/summary");
        const on = s.stations.filter((x) => x.online);
        synced.value = on.length > 0 && on.every((x) => x.gallery_version >= saved.version);
      } catch (_) { /* bỏ qua */ }
      if (!synced.value && step.value === 3) syncTimer = setTimeout(pollSync, 1500);
    };
    const identifyLoop = async () => {
      clearTimeout(idTimer);
      if (step.value !== 3) return;
      try {
        const blob = await grab();
        if (blob) {
          const fd = new FormData(); fd.append("file", blob, "id.jpg");
          const r = await api("/api/faces/identify", { method: "POST", body: fd });
          idr.thr = r.threshold;
          if (r.status === "no_face") Object.assign(idr, { text: "Không thấy khuôn mặt", tone: "idle" });
          else if (r.status === "pass") Object.assign(idr, { text: `✓ ${r.person.full_name}${r.person.person_type === "staff" ? " · Thầy cô – hợp lệ" : r.person.class_name ? " · " + r.person.class_name : ""} (${r.score.toFixed(2)})`, tone: r.person.person_id === saved.personId ? "ok" : "warn" });
          else Object.assign(idr, { text: `Chưa nhận diện (điểm cao nhất ${r.score.toFixed(2)})`, tone: "bad" });
        }
      } catch (_) { /* bỏ qua */ }
      idTimer = setTimeout(identifyLoop, 1000);
    };
    const reset = () => {
      Object.assign(f, blank(f.person_type)); existing.value = null; mode.value = "new"; uploads.value = [];
      poses.value = (useExtra.value ? [...POSES, ...EXTRA_POSES] : POSES).map((p) => ({ ...p, shot: null })); target.value = 0;
      step.value = 1; clearTimeout(idTimer);
    };
    onMounted(async () => { classes.value = await api("/api/classes"); timer = setInterval(tick, 700); });
    onUnmounted(() => { clearInterval(timer); clearTimeout(idTimer); clearTimeout(syncTimer); stopCam(); });
    return { step, mode, existing, error, f, classes, newClass, nc, video, stream, camError, auto, flash, useExtra, poses, target, uploads, feedback,
      saving, saved, synced, idr, className, isStaff, who, profileLine, setType, canNext1, shotCount, src, addClass, startCam, manual, onFiles, onDrop, toStep2, save, reset };
  },
};

// ---------------------------------------------------------------- Lớp, camera

const CatalogView = {
  props: ["user"],
  template: `<div class="cat">
    <section class="panel">
      <div class="cat-head"><h2>Lớp học <small class="muted">{{ classes.length }} lớp · {{ total }} học sinh</small></h2></div>
      <div class="cat-classes">
        <div v-for="c in classes" :key="c.class_id" class="cat-class">
          <div class="cat-cn">{{ c.name }}</div>
          <div class="cat-cs">{{ c.school_year }}</div>
          <div class="cat-cc"><b>{{ counts[c.class_id] || 0 }}</b> học sinh</div>
          <button v-if="isAdmin" class="cat-del" type="button" @click="delClass(c)" title="Xóa lớp" aria-label="Xóa lớp">✕</button>
        </div>
        <div v-if="!classes.length" class="muted">Chưa có lớp nào. Thêm lớp bên dưới hoặc nhập danh sách học sinh ở trang Khuôn mặt trong video.</div>
      </div>
      <div class="row" v-if="isAdmin" style="margin-top:14px">
        <label>Tên lớp<input v-model.trim="nc.name" placeholder="VD: 10A3" style="width:140px"></label>
        <label>Năm học<input v-model.trim="nc.school_year" style="width:130px"></label>
        <button class="primary" type="button" :disabled="!nc.name" @click="addClass">+ Thêm lớp</button>
      </div>
    </section>
    <section class="panel">
      <div class="cat-head"><h2>Camera / trạm <small class="muted">{{ cameras.length }}</small></h2></div>
      <div class="cat-cams">
        <article v-for="c in cameras" :key="c.camera_id" class="cat-cam">
          <header><b>{{ c.gate_name }}</b><span class="badge" :class="c.is_active ? 'pass' : 'unknown'">{{ c.is_active ? 'Đang bật' : 'Tắt' }}</span></header>
          <dl><dt>Mã</dt><dd><code>{{ c.camera_id }}</code></dd><dt>Chế độ</dt><dd>{{ (c.config || {}).mode === 'lane' ? 'Chốt có barrier (mỗi lượt một học sinh)' : 'Quét dòng người đi vào' }}</dd>
            <dt>Nguồn</dt><dd class="cat-src" :title="c.source_uri">{{ c.source_uri }}</dd></dl>
          <details v-if="isAdmin"><summary>Cấu hình nâng cao</summary>
            <textarea v-model="cfgText[c.camera_id]" rows="5"></textarea>
            <div class="row"><button class="primary" type="button" @click="saveCam(c)">Lưu cấu hình</button></div>
          </details>
        </article>
      </div>
      <details v-if="isAdmin" class="cat-new"><summary>+ Thêm camera mới</summary>
        <div class="row" style="margin-top:8px">
          <input v-model.trim="ncam.camera_id" placeholder="Mã (lane-2)" style="width:120px">
          <input v-model.trim="ncam.gate_name" placeholder="Tên cổng" style="width:150px">
          <input v-model.trim="ncam.source_uri" placeholder="0 (webcam) / rtsp://..." style="flex:1">
          <button class="primary" type="button" @click="addCam">Thêm camera</button>
        </div>
      </details>
      <p class="small muted" style="margin-top:10px">Nguồn video của camera được chọn trực tiếp ở trang Giám sát (video tải lên, webcam, camera IP).</p>
    </section>
    <p class="error" v-if="error">{{ error }}</p>
  </div>`,
  setup(props) {
    const classes = ref([]); const cameras = ref([]); const cfgText = reactive({}); const error = ref(""); const counts = reactive({});
    const nc = reactive({ name: "", school_year: "2026-2027" });
    const ncam = reactive({ camera_id: "", gate_name: "", source_uri: "" });
    const isAdmin = computed(() => props.user.role === "admin");
    const total = computed(() => Object.values(counts).reduce((a, b) => a + b, 0));
    const load = async () => {
      classes.value = await api("/api/classes"); cameras.value = await api("/api/cameras");
      cameras.value.forEach((c) => (cfgText[c.camera_id] = JSON.stringify(c.config, null, 2)));
      const ps = await api("/api/persons?" + qs({ person_type: "student", active: true, limit: 2000 }));
      Object.keys(counts).forEach((k) => delete counts[k]);
      ps.forEach((p) => { if (p.class_id) counts[p.class_id] = (counts[p.class_id] || 0) + 1; });
    };
    const wrap = (fn) => async (...a) => { error.value = ""; try { await fn(...a); await load(); } catch (e) { error.value = e.message; } };
    const addClass = wrap(async () => { await api("/api/classes", { json: { ...nc } }); nc.name = ""; });
    const delClass = wrap(async (c) => { if (confirm(`Xóa lớp ${c.name}?`)) await api(`/api/classes/${c.class_id}`, { method: "DELETE" }); });
    const addCam = wrap(async () => { await api("/api/cameras", { json: { ...ncam, config: { mode: "lane" } } }); ncam.camera_id = ncam.gate_name = ncam.source_uri = ""; });
    const saveCam = wrap(async (c) => { await api(`/api/cameras/${c.camera_id}`, { method: "PATCH", json: { config: JSON.parse(cfgText[c.camera_id]) } }); });
    onMounted(load);
    return { classes, cameras, cfgText, counts, total, nc, ncam, isAdmin, addClass, delClass, addCam, saveCam, error };
  },
};

// ---------------------------------------------------------------- Cấu hình luật

const PolicyView = {
  props: ["user"],
  template: `<div class="panel">
    <h2>Cấu hình luật <span class="muted small">rule_version {{ version }}</span></h2>
    <table>
      <thead><tr><th>Khóa</th><th>Giá trị (JSON)</th></tr></thead>
      <tbody><tr v-for="(v, k) in texts" :key="k">
        <td><code>{{ k }}</code><div class="small muted">{{ HELP[k] || '' }}</div></td>
        <td><textarea v-model="texts[k]" :rows="v.split('\\n').length" :disabled="!isAdmin || k==='gallery_version'"></textarea></td>
      </tr></tbody>
    </table>
    <div class="row" style="margin-top:8px" v-if="isAdmin">
      <button class="primary" @click="save">Lưu thay đổi</button>
      <span class="small muted">Lưu sẽ tăng rule_version; các lượt vào sau đó ghi phiên bản luật mới.</span>
    </div>
    <p class="error" v-if="error">{{ error }}</p><p class="ok" v-if="msg">{{ msg }}</p>
  </div>`,
  setup(props) {
    const texts = reactive({}); const orig = {}; const version = ref(0); const error = ref(""); const msg = ref("");
    const isAdmin = computed(() => props.user.role === "admin");
    const HELP = {
      timezone: "Múi giờ tính ngày điểm danh (system = theo máy tính)",
      face_match_threshold: "Ngưỡng cosine để xác định người",
      face_match_margin: "Khoảng cách tối thiểu giữa ứng viên 1 và 2",
      dedup_window_seconds: "Cửa sổ chống ghi trùng tại gateway",
      vehicle_compatibility: "Loại xe đăng ký -> các kết quả AI được coi là khớp",
      helmet_required_vehicles: "Nhóm xe phải đội mũ",
      motorcycle_max_cc: "Dung tích xe máy tối đa được phép (null = không giới hạn)",
      motorcycle_subtype_check: "Đối chiếu dáng xe: xe đăng ký ≤ 50cc mà camera thấy dáng xe máy thường → Chưa rõ (không khớp đăng ký)",
      vehicle_use_ai_type: "Chưa đăng ký xe: kết luận phương tiện theo loại xe AI (xe máy thường = vi phạm)",
      helmet_use_ai_vehicle_type: "Chưa đăng ký xe: xét có phải đội mũ theo loại xe AI ở chốt (xe điện, xe máy phải đội)",
      ai_vehicle_type_min_confidence: "Độ tin cậy tối thiểu của loại xe AI để áp dụng luật mũ",
      vehicle_subtype_min_confidence: "Độ tin cậy tối thiểu của model dáng xe để áp dụng luật trên",
      uniform_check_enabled: "Bật kết luận đồng phục (Đạt/Vi phạm). Khi tắt, nhãn AI vẫn được ghi để đối chiếu",
      uniform_min_confidence: "Độ tin cậy tối thiểu để kết luận đồng phục; thấp hơn = Chưa rõ",
      evidence_retention_days: "Số ngày giữ ảnh/clip bằng chứng",
      evidence_clip_enabled: "Ghi clip video ngắn cho mỗi lượt vào",
      audio_enabled: "Phát âm thanh cảnh báo thu sẵn tại trạm (loa nối với máy trạm): chuông + giọng đọc đạt / vi phạm / chưa nhận diện",
      audio_violation_detail: "Đọc cụ thể từng lỗi (mũ, phương tiện, đồng phục); tắt = chỉ đọc 'Mời bạn gặp thầy cô trực cổng'",
      tts_enabled: "Phát loa (worker nền)",
      tts_messages: "Nội dung loa; {short_name} = tên gọi",
      gallery_version: "Tự tăng khi dữ liệu khuôn mặt thay đổi",
    };
    const load = async () => {
      const r = await api("/api/policy"); version.value = r.rule_version;
      for (const [k, v] of Object.entries(r.values)) { texts[k] = JSON.stringify(v, null, 2); orig[k] = texts[k]; }
    };
    const save = async () => {
      error.value = ""; msg.value = "";
      const values = {};
      try { for (const k of Object.keys(texts)) if (texts[k] !== orig[k]) values[k] = JSON.parse(texts[k]); }
      catch (e) { error.value = "JSON không hợp lệ: " + e.message; return; }
      if (!Object.keys(values).length) { msg.value = "Không có thay đổi"; return; }
      try { await api("/api/policy", { method: "PUT", json: { values } }); msg.value = "Đã lưu"; load(); } catch (e) { error.value = e.message; }
    };
    onMounted(load);
    return { texts, version, isAdmin, save, error, msg, HELP };
  },
};

// ---------------------------------------------------------------- Đồng bộ gallery

const SyncView = {
  props: ["user", "lastMessage"],
  template: `<div class="panel">
    <h2>Đồng bộ dữ liệu khuôn mặt</h2>
    <p>Backend: <b>gallery_version {{ st.gallery_version }}</b> · {{ st.embeddings }} embedding đang dùng</p>
    <table>
      <thead><tr><th>Gateway</th><th>gallery_version</th><th>Trạng thái</th><th>Lần cuối liên lạc</th><th>Camera</th><th>Hiệu năng</th><th></th></tr></thead>
      <tbody>
        <tr v-for="g in st.gateways" :key="g.gateway_id">
          <td>{{ g.gateway_id }}</td><td>{{ g.gallery_version }}</td>
          <td><span class="badge" :class="g.gallery_version === st.gallery_version ? 'pass' : 'unknown'">{{ g.gallery_version === st.gallery_version ? 'Đã đồng bộ' : 'Chưa đồng bộ' }}</span>
              <span v-if="g.sync_requested_at" class="badge info">Đang chờ đồng bộ</span></td>
          <td><span class="dot" :class="online(g) ? 'on' : 'off'"></span>{{ fmtDateTime(g.last_seen_at) }}</td>
          <td>{{ (g.info.camera_ids || []).join(', ') }}</td>
          <td class="small">{{ g.info.frames || 0 }} frame · {{ g.info.events || 0 }} event · {{ g.info.infer_ms || 0 }} ms/frame</td>
          <td><button v-if="isAdmin" @click="sync(g.gateway_id)">Đồng bộ ngay</button></td>
        </tr>
        <tr v-if="!st.gateways.length"><td colspan="7" class="muted">Chưa có gateway nào kết nối</td></tr>
      </tbody>
    </table>
    <div class="row" style="margin-top:8px" v-if="isAdmin">
      <button class="primary" @click="sync(null)">Đồng bộ ngay tất cả</button>
      <button @click="recompute">Tính lại embedding (khi đổi model)</button>
    </div>
    <p class="ok" v-if="msg">{{ msg }}</p><p class="error" v-if="error">{{ error }}</p>
  </div>`,
  setup(props) {
    const st = ref({ gallery_version: 0, embeddings: 0, gateways: [] }); const msg = ref(""); const error = ref("");
    const isAdmin = computed(() => props.user.role === "admin");
    const load = async () => { st.value = await api("/api/gallery/status"); };
    const sync = async (gid) => {
      const r = await api(`/api/gallery/sync?${qs({ gateway_id: gid })}`, { method: "POST" });
      msg.value = `Đã gửi yêu cầu đồng bộ tới ${r.requested} gateway`; load();
    };
    const recompute = async () => {
      error.value = "";
      try { const r = await api("/api/gallery/recompute", { method: "POST" }); msg.value = `Đã tính lại ${r.recomputed} embedding`; load(); }
      catch (e) { error.value = e.message; }
    };
    const online = (g) => g.last_seen_at && Date.now() - new Date(g.last_seen_at).getTime() < 20000;
    let timer;
    watch(() => props.lastMessage, (m) => { if (m && m.type === "gateway") load(); });
    onMounted(() => { load(); timer = setInterval(load, 10000); });
    onUnmounted(() => clearInterval(timer));
    return { st, msg, error, isAdmin, sync, recompute, online, fmtDateTime };
  },
};

// ---------------------------------------------------------------- Tài khoản

const UsersView = {
  template: `<div class="panel">
    <h2>Tài khoản</h2>
    <table><thead><tr><th>Tên đăng nhập</th><th>Vai trò</th><th>Trạng thái</th><th></th></tr></thead>
      <tbody><tr v-for="u in users" :key="u.user_id">
        <td>{{ u.username }}</td>
        <td><select :value="u.role" @change="update(u, {role: $event.target.value})"><option v-for="(l,k) in ROLES" :value="k">{{ l }}</option></select></td>
        <td>{{ u.is_active ? 'Hoạt động' : 'Khóa' }}</td>
        <td><button @click="update(u, {is_active: !u.is_active})">{{ u.is_active ? 'Khóa' : 'Mở khóa' }}</button>
            <button @click="resetPw(u)">Đặt lại mật khẩu</button></td>
      </tr></tbody></table>
    <div class="row" style="margin-top:8px">
      <input v-model="nu.username" placeholder="Tên đăng nhập"><input v-model="nu.password" type="password" placeholder="Mật khẩu (>= 6 ký tự)">
      <select v-model="nu.role"><option v-for="(l,k) in ROLES" :value="k">{{ l }}</option></select>
      <button class="primary" @click="create">Tạo</button>
    </div>
    <p class="error" v-if="error">{{ error }}</p>
  </div>`,
  setup() {
    const users = ref([]); const error = ref(""); const nu = reactive({ username: "", password: "", role: "viewer" });
    const load = async () => { users.value = await api("/api/users"); };
    const wrap = (fn) => async (...a) => { error.value = ""; try { await fn(...a); await load(); } catch (e) { error.value = e.message; } };
    const create = wrap(async () => { await api("/api/users", { json: { ...nu } }); nu.username = ""; nu.password = ""; });
    const update = wrap(async (u, body) => { await api(`/api/users/${u.user_id}`, { method: "PATCH", json: body }); });
    const resetPw = wrap(async (u) => { const p = prompt(`Mật khẩu mới cho ${u.username}:`); if (p) await api(`/api/users/${u.user_id}`, { method: "PATCH", json: { password: p } }); });
    onMounted(load);
    return { users, error, nu, create, update, resetPw, ROLES };
  },
};

// ---------------------------------------------------------------- Ứng dụng

const svg = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
const ICONS = {
  gate: svg('<path d="M3 21V8l9-5 9 5v13"/><path d="M7 21v-8h10v8"/><path d="M12 13v8"/>'),
  live: svg('<circle cx="12" cy="12" r="2.5"/><path d="M6.3 6.3a8 8 0 0 0 0 11.4M17.7 6.3a8 8 0 0 1 0 11.4M9.2 9.2a4 4 0 0 0 0 5.6M14.8 9.2a4 4 0 0 1 0 5.6"/>'),
  search: svg('<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>'),
  attendance: svg('<rect x="4" y="4" width="16" height="17" rx="2"/><path d="M8 2v4M16 2v4M8 13l2.5 2.5L16 10"/>'),
  stats: svg('<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>'),
  persons: svg('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7M18 14a6 6 0 0 1 3.5 6"/>'),
  catalog: svg('<rect x="3" y="7" width="13" height="10" rx="2"/><path d="m16 11 5-3v8l-5-3"/>'),
  policy: svg('<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>'),
  sync: svg('<path d="M20 11a8 8 0 0 0-14.3-4.9L4 8M4 4v4h4M4 13a8 8 0 0 0 14.3 4.9L20 16M20 20v-4h-4"/>'),
  users: svg('<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>'),
  list: svg('<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="3.5" cy="6" r="1"/><circle cx="3.5" cy="12" r="1"/><circle cx="3.5" cy="18" r="1"/>'),
  help: svg('<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6"/><circle cx="12" cy="17" r=".6" fill="currentColor"/>'),
  alert: svg('<path d="M10.3 3.9 2.4 17.5A2 2 0 0 0 4.1 20.5h15.8a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4"/><circle cx="12" cy="16.5" r=".6" fill="currentColor"/>'),
  filter: svg('<path d="M3 5h18l-7 8v6l-4-2v-4z"/>'),
  download: svg('<path d="M12 4v11M7 10l5 5 5-5M4 20h16"/>'),
  table: svg('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 10v10"/>'),
  moon: svg('<path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5z"/>'),
  sun: svg('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'),
};

// ---------------------------------------------------------------- trang giám sát

const BRAND = { name: "SafeGate AI", tagline: "Giám sát nề nếp & an toàn giao thông học đường" };
const HELMET_AI = { on: "Có đội mũ", off: "Không đội mũ", unknown: "Chưa thấy rõ" };
const HELMET_REQUIRED_AI = ["xe_dien", "xe_may", "xe_may_50cc", "xe_may_thuong"];
const LANE_STATE_TEXT = { idle: "Sẵn sàng – chờ học sinh", present: "Phát hiện học sinh", capture: "Đang phân tích…", leaving: "Hoàn tất lượt kiểm tra" };
const TONE_TEXT = { pass: "Đạt", fail: "Vi phạm", unknown: "Chưa rõ", none: "Không áp dụng" };
function svg0(d) { return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`; }
const LAYER_ICONS = {
  face: svg0('<circle cx="12" cy="9" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/><path d="M3 7V4h3M21 7V4h-3"/>'),
  helmet: svg0('<path d="M3 15a9 9 0 0 1 18 0v2H3z"/><path d="M12 6v5M8 17v3h8v-3"/>'),
  vehicle: svg0('<circle cx="6" cy="17" r="3"/><circle cx="18" cy="17" r="3"/><path d="M6 17h4l3-7h4l1 7M13 10l-2-4H8"/>'),
  uniform: svg0('<path d="M8 3 4 6l2 4 2-1v12h8V9l2 1 2-4-4-3c-1 2-2.5 3-4 3S9 5 8 3z"/>'),
};
const MI = {
  gate: svg0('<path d="M4 21V7M4 10h16M4 14h16"/><path d="M8 10l3 4M13 10l3 4"/><circle cx="4" cy="5" r="2"/>'),
  video: svg0('<rect x="3" y="5" width="13" height="14" rx="2"/><path d="m16 10 5-3v10l-5-3"/>'),
  webcam: svg0('<circle cx="12" cy="10" r="6"/><circle cx="12" cy="10" r="2"/><path d="M8 21h8M12 16v5"/>'),
  ipcam: svg0('<path d="M3 8l12-4 2 6-12 4z"/><path d="M7 13l1 4h3M17 9l4-1"/>'),
  upload: svg0('<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>'),
  replay: svg0('<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>'),
  stop: svg0('<rect x="6" y="6" width="12" height="12" rx="2"/>'),
  expand: svg0('<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>'),
  shrink: svg0('<path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5"/>'),
  bell: svg0('<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 21h4"/>'),
  bellOff: svg0('<path d="M6 16V11a6 6 0 0 1 9.5-4.9M18 11v5l2 2H8"/><path d="M10 21h4M3 3l18 18"/>'),
  trash: svg0('<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>'),
  play: svg0('<path d="M7 4v16l13-8z"/>'),
  chevron: svg0('<path d="m6 9 6 6 6-6"/>'),
  close: svg0('<path d="M6 6l12 12M18 6 6 18"/>'),
};

// Phân tích 4 lớp kiểm tra của một lượt: ưu tiên kết luận của backend (luật), thiếu thì suy ra từ quan sát AI
function analyzeLayers(e) {
  if (isExemptEvent(e)) {
    const p = e.person;
    const skip = { tone: "none", value: "Không áp dụng", note: "Thầy cô / nhân viên – miễn kiểm tra", conf: null };
    return [
      { key: "face", label: "Khuôn mặt", tone: "pass", value: p.full_name, note: ["Thầy cô / NV", p.position, p.code].filter(Boolean).join(" · "), conf: typeof e.face_confidence === "number" ? e.face_confidence : null },
      { key: "helmet", label: "Mũ bảo hiểm", ...skip },
      { key: "vehicle", label: "Phương tiện", ...skip },
      { key: "uniform", label: "Đồng phục", ...skip },
    ];
  }
  const obs = e.observations || {};
  const vs = e.violations || [];
  const vio = (t) => vs.find((v) => v.violation_type === t);
  const conf = (x) => (typeof x === "number" ? x : null);
  const veh = obs.vehicle || {};
  const vt = veh.vehicle_type || {};
  const walking = !veh.association || veh.association === "none";
  const aiType = walking ? "di_bo" : vt.label;

  const face = e.person
    ? { tone: "pass", value: e.person.full_name, note: [e.person.class_name ? "Lớp " + e.person.class_name : null, e.person.code].filter(Boolean).join(" · "), conf: conf(e.face_confidence) }
    : { tone: "unknown", value: "Chưa có trong dữ liệu", note: "Chưa đăng ký khuôn mặt hoặc nhìn chưa rõ", conf: null };

  let vehicle;
  const vv = vio("vehicle");
  const vValue = walking ? "Đi bộ" : VTYPE_AI[vt.label] || VCLASS[veh.class] || "Chưa rõ loại xe";
  const vConf = walking ? null : conf(vt.confidence) ?? conf(veh.confidence);
  if (vv) vehicle = { tone: vv.result, value: vValue, conf: vConf, note: vv.result === "pass" ? "Phương tiện hợp lệ" : REASON[(vv.detail || {}).reason] || (vv.result === "fail" ? "Không hợp lệ" : "Cần xem lại") };
  else if (walking) vehicle = { tone: "pass", value: vValue, conf: null, note: "Không dùng phương tiện" };
  else if (aiType === "xe_may_thuong") vehicle = { tone: "fail", value: vValue, conf: vConf, note: "Xe trên 50 cm³ – không hợp lệ" };
  else if (!aiType || aiType === "xe_may" || (vConf ?? 0) < 0.6) vehicle = { tone: "unknown", value: vValue, conf: vConf, note: "Chưa xác định chắc chắn" };
  else vehicle = { tone: "pass", value: vValue, conf: vConf, note: "Phương tiện hợp lệ" };

  let helmet;
  const hv = vio("helmet");
  const ho = obs.helmet || {};
  const hValue = HELMET_AI[ho.status] || "Chưa thấy rõ";
  if (hv) helmet = { tone: hv.result, value: hValue, conf: conf(ho.confidence), note: hv.result === "fail" ? "Bắt buộc đội mũ khi đi xe này" : hv.result === "pass" ? "Đúng quy định" : REASON[(hv.detail || {}).reason] || "Cần xem lại" };
  else if (walking || aiType === "xe_dap" || vs.length) helmet = { tone: "none", value: walking ? "Không áp dụng" : hValue, conf: walking ? null : conf(ho.confidence), note: walking ? "Đi bộ" : "Không bắt buộc với phương tiện này" };
  else if (HELMET_REQUIRED_AI.includes(aiType) && ho.status === "off" && (ho.confidence ?? 0) >= 0.5) helmet = { tone: "fail", value: hValue, conf: conf(ho.confidence), note: "Bắt buộc đội mũ khi đi xe này" };
  else if (ho.status === "on" && (ho.confidence ?? 0) >= 0.5) helmet = { tone: "pass", value: hValue, conf: conf(ho.confidence), note: "Đúng quy định" };
  else helmet = { tone: "unknown", value: hValue, conf: conf(ho.confidence), note: REASON[ho.reason] || "Cần xem lại" };

  let uniform;
  const uv = vio("uniform");
  const uo = obs.uniform || {};
  const uValue = UNIFORM[uo.label] ? UNIFORM[uo.label][0].toUpperCase() + UNIFORM[uo.label].slice(1) : "Chưa thấy rõ";
  if (uv && (uv.detail || {}).reason !== "check_disabled") uniform = { tone: uv.result, value: uValue, conf: conf(uo.confidence), note: uv.result === "pass" ? "Đúng đồng phục" : uv.result === "fail" ? "Không mặc đồng phục" : REASON[(uv.detail || {}).reason] || "Cần xem lại" };
  else if (uo.status === "pass" && UNIFORM_REVIEW.includes(uo.label) && (uo.confidence ?? 0) >= 0.85) uniform = { tone: "unknown", value: uValue, conf: conf(uo.confidence), note: REASON.label_needs_review };
  else if ((uo.status === "pass" || uo.status === "fail") && (uo.confidence ?? 0) >= 0.85) uniform = { tone: uv ? "none" : uo.status, value: uValue, conf: conf(uo.confidence), note: uv ? "Nhà trường chưa bật kiểm tra đồng phục" : uo.status === "pass" ? "Đúng đồng phục" : "Không mặc đồng phục" };
  else uniform = { tone: "unknown", value: uValue, conf: conf(uo.confidence), note: "Chưa xác định chắc chắn" };

  return [
    { key: "face", label: "Khuôn mặt", ...face },
    { key: "helmet", label: "Mũ bảo hiểm", ...helmet },
    { key: "vehicle", label: "Phương tiện", ...vehicle },
    { key: "uniform", label: "Đồng phục", ...uniform },
  ];
}

function overallVerdict(e, layers) {
  if (isExemptEvent(e)) return { tone: "pass", title: "Hợp lệ", sub: "Kính chào thầy cô" };
  const fails = layers.filter((l) => l.key !== "face" && l.tone === "fail");
  if (fails.length) return { tone: "fail", title: "Vi phạm", sub: fails.map((l) => l.label).join(" · ") };
  if (!e.person) return { tone: "unknown", title: "Chưa nhận diện", sub: "Mời gặp giám thị trực cổng" };
  if (layers.some((l) => l.tone === "unknown")) return { tone: "unknown", title: "Cần xem lại", sub: "Có tiêu chí chưa xác định chắc chắn" };
  return { tone: "pass", title: "Hợp lệ", sub: "Mời bạn qua cổng" };
}
const verdictOf = (e) => overallVerdict(e, analyzeLayers(e));

// Tiếng báo ngắn (WebAudio): đạt = hai tiếng cao, vi phạm = hai tiếng trầm
function chime(kind) {
  try {
    const ctx = chime.ctx || (chime.ctx = new (window.AudioContext || window.webkitAudioContext)());
    const notes = kind === "fail" ? [[440, 0], [330, 0.22]] : kind === "pass" ? [[880, 0], [1320, 0.12]] : [[660, 0]];
    for (const [f, t] of notes) {
      const o = ctx.createOscillator(); const g = ctx.createGain();
      o.type = "sine"; o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, ctx.currentTime + t);
      g.gain.exponentialRampToValueAtTime(0.25, ctx.currentTime + t + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + t + 0.35);
      o.connect(g).connect(ctx.destination); o.start(ctx.currentTime + t); o.stop(ctx.currentTime + t + 0.4);
    }
  } catch (_) { /* trình duyệt chặn âm thanh */ }
}

// Âm thanh cảnh báo thu sẵn (/static/audio/*.wav), cùng quy tắc với checkin.audio.cues() ở trạm
const AUDIO_ORDER = ["helmet", "vehicle", "uniform"];
// Một thông báo cho cả lượt xe: vi phạm (gộp lỗi của mọi người) > chưa nhận diện > hợp lệ > thầy cô
function audioCues(events, detail = true) {
  const fails = new Set(); let unknown = false; let student = false;
  for (const e of [].concat(events)) {
    if (!e.person) unknown = true;
    else if (!isExemptEvent(e)) {
      student = true;
      (e.violations || []).filter((v) => v.result === "fail").forEach((v) => fails.add(v.violation_type));
    }
  }
  if (fails.size) return ["chime_fail", ...(detail ? AUDIO_ORDER.filter((t) => fails.has(t)).map((t) => "fail_" + t) : []), "violation"];
  if (unknown) return ["chime_info", "unknown"];
  return ["chime_pass", student ? "pass" : "staff"];
}
// Xe chở nhiều người: chờ 0,5 giây gom kết quả cả lượt rồi phát một lần; người đến muộn chỉ phát thêm khi kết luận đổi
const visitAudio = new Map();
function announceVisit(e) {
  const visit = ((e.observations || {}).lane || {}).visit;
  if (visit == null) { playCues(audioCues(e)); return; }
  const key = e.camera_id + ":" + visit;
  let st = visitAudio.get(key);
  // số lượt xe đếm lại từ 1 khi trạm đổi nguồn video: quá 15 giây coi là lượt mới
  if (!st || Date.now() - st.seen > 15000) { st = { events: [], played: "", timer: null }; visitAudio.delete(key); visitAudio.set(key, st); }
  st.seen = Date.now();
  if (visitAudio.size > 20) visitAudio.delete(visitAudio.keys().next().value);
  st.events.push(e);
  if (st.timer) return;
  st.timer = setTimeout(() => {
    st.timer = null;
    const names = audioCues(st.events);
    if (names.join() === st.played) return;
    st.played = names.join(); playCues(names);
  }, 500);
}
// Phát lần lượt; nhiều người cùng lượt thì xếp hàng (giữ tối đa 3 lượt chờ), lỗi tải file thì quay về tiếng bíp
const cuePlayer = { queue: [], playing: false, cache: {} };
function playCues(names) {
  cuePlayer.queue.push(names);
  if (cuePlayer.queue.length > 3) cuePlayer.queue.splice(0, cuePlayer.queue.length - 3);
  if (!cuePlayer.playing) nextCue();
}
function nextCue() {
  const cur = cuePlayer.queue[0];
  if (!cur) { cuePlayer.playing = false; return; }
  const name = cur.shift();
  if (!cur.length) cuePlayer.queue.shift();
  if (!name) { nextCue(); return; }
  cuePlayer.playing = true;
  const a = cuePlayer.cache[name] || (cuePlayer.cache[name] = new Audio(`/static/audio/${name}.wav`));
  a.currentTime = 0;
  a.onended = nextCue;
  a.onerror = () => { if (name.startsWith("chime_")) chime(name.slice(6)); nextCue(); };
  const p = a.play();
  if (p && p.catch) p.catch(() => { if (name.startsWith("chime_")) chime(name.slice(6)); cuePlayer.queue = []; cuePlayer.playing = false; });
}

const fmtSize = (b) => (b >= 1 << 30 ? (b / (1 << 30)).toFixed(1) + " GB" : b >= 1 << 20 ? (b / (1 << 20)).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB");
function sourceInfo(uri, webcams) {
  if (!uri) return { kind: "none", icon: MI.video, label: "Chưa chọn nguồn" };
  if (/^\d+$/.test(uri)) {
    const w = (webcams || []).find((c) => String(c.index) === uri);
    return { kind: "webcam", icon: MI.webcam, label: w ? `${w.name} (video${w.index})` : `Webcam video${uri}` };
  }
  if (/^(rtsps?|https?):\/\//i.test(uri)) return { kind: "rtsp", icon: MI.ipcam, label: uri.replace(/\/\/[^@/]*@/, "//***@") };
  const name = uri.split("/").pop().replace(/^\d{8}-\d{6}_/, "");
  return { kind: "file", icon: MI.video, label: name };
}

// Kết quả phân tích một lượt (cột bên phải)
const ResultCard = {
  props: ["ev", "compact"],
  emits: ["open"],
  template: `<article class="rk" :class="['rk-' + verdict.tone, { 'rk-compact': compact }]" @click="$emit('open', ev.event_id)">
    <div class="rk-head">
      <span class="rk-verdict"><i></i>{{ verdict.title }}</span>
      <span class="rk-meta"><span v-if="rider" class="rk-rider">{{ rider }}</span>{{ time }}</span>
    </div>
    <div class="rk-who">
      <img v-if="ev.evidence && ev.evidence.face_crop" class="rk-face" :src="'/api/events/' + ev.event_id + '/evidence/face_crop'" alt="">
      <span v-else class="rk-face rk-face-none">?</span>
      <div class="rk-id">
        <b>{{ ev.person ? ev.person.full_name : 'Chưa xác định danh tính' }}</b>
        <span class="rk-sub"><span v-if="ev.person && ev.person.class_name" class="rk-class">{{ ev.person.class_name }}</span>{{ ev.person ? ev.person.code : 'Khuôn mặt chưa có trong dữ liệu nhà trường' }}</span>
        <span class="rk-note">{{ verdict.sub }}</span>
      </div>
    </div>
    <ul class="rk-layers">
      <li v-for="l in layers" :key="l.key" :class="'t-' + l.tone">
        <span class="rk-ico" v-html="LAYER_ICONS[l.key]"></span>
        <span class="rk-l"><small>{{ l.label }}</small><b :title="l.value">{{ l.value }}</b><em :title="l.note">{{ l.note }}</em></span>
        <span class="rk-r"><span class="rk-chip">{{ TONE_TEXT[l.tone] }}</span>
          <span v-if="l.conf != null && l.key !== 'face'" class="rk-conf">{{ Math.round(l.conf * 100) }}%</span></span>
      </li>
    </ul>
  </article>`,
  setup(props) {
    const layers = computed(() => analyzeLayers(props.ev));
    const verdict = computed(() => overallVerdict(props.ev, layers.value));
    const lane = (props.ev.observations || {}).lane || {};
    const rider = lane.riders > 1 ? `Người ${(lane.rider || 0) + 1}/${lane.riders}` : "";
    return { layers, verdict, rider, time: fmtTime(props.ev.occurred_at), LAYER_ICONS, TONE_TEXT };
  },
};

// Hộp chọn nguồn video: video tải lên / webcam / camera IP
const SourcePicker = {
  props: ["camera", "current", "loop", "webcams"],
  emits: ["close", "chosen"],
  template: `<div class="sp-backdrop" @click.self="$emit('close')">
    <div class="sp" role="dialog" aria-modal="true" aria-label="Chọn nguồn video">
      <header class="sp-head"><div><h2>Chọn nguồn video</h2><p>Trạm {{ camera ? camera.gate_name : '' }} sẽ phân tích nguồn bạn chọn</p></div>
        <button class="sp-x" type="button" aria-label="Đóng" @click="$emit('close')" v-html="MI.close"></button></header>
      <nav class="sp-tabs">
        <button v-for="t in tabs" :key="t.id" type="button" :class="{ on: tab === t.id }" @click="tab = t.id"><span v-html="t.icon"></span>{{ t.label }}</button>
      </nav>
      <div class="sp-body" v-if="tab === 'file'">
        <label class="sp-drop" :class="{ over: dragOver, busy: uploading }" @dragover.prevent="dragOver = true" @dragleave="dragOver = false" @drop.prevent="onDrop">
          <input type="file" accept="video/*,.mkv" @change="onPick" :disabled="uploading" hidden>
          <span class="sp-drop-ico" v-html="MI.upload"></span>
          <template v-if="!uploading"><b>Kéo thả video vào đây hoặc bấm để chọn</b><small>MP4, AVI, MOV, MKV, WEBM · tối đa 2 GB</small></template>
          <template v-else><b>Đang tải lên {{ uploadName }}… {{ progress }}%</b><span class="sp-progress"><i :style="{ width: progress + '%' }"></i></span></template>
        </label>
        <p v-if="error" class="sp-error">{{ error }}</p>
        <div class="sp-list">
          <div v-if="!videos.length" class="sp-empty">Chưa có video nào. Tải video lên để trạm phân tích.</div>
          <div v-for="v in videos" :key="v.name" class="sp-item" :class="{ cur: v.source_uri === current }">
            <img :src="'/api/videos/' + encodeURIComponent(v.name) + '/thumb'" alt="" loading="lazy" @error="$event.target.style.visibility = 'hidden'">
            <div class="sp-item-t"><b :title="v.title">{{ v.title }}</b><small>{{ fmtSize(v.size) }} · {{ new Date(v.uploaded_at * 1000).toLocaleString('vi-VN', { hour12: false }) }}</small></div>
            <span v-if="v.source_uri === current" class="sp-cur">Đang dùng</span>
            <button type="button" class="sp-del" title="Xóa video" @click="remove(v)" v-html="MI.trash"></button>
            <button type="button" class="primary sp-play" @click="choose(v.source_uri)"><span v-html="MI.play"></span>Phân tích</button>
          </div>
        </div>
        <label class="sp-check"><input type="checkbox" v-model="loopOpt"> Phát lặp lại khi hết video</label>
      </div>
      <div class="sp-body" v-else-if="tab === 'webcam'">
        <p class="sp-hint">Camera gắn trực tiếp vào máy chạy trạm (USB ngoài / camera tích hợp). Trạm tự quét lại khi cắm / rút webcam.</p>
        <p v-if="error" class="sp-error">{{ error }}</p>
        <div v-if="camList.length" class="sp-cams">
          <button v-for="c in camList" :key="c.index" type="button" class="sp-cam" :class="{ cur: current === String(c.index) }" @click="choose(String(c.index))">
            <span v-html="MI.webcam"></span><b :title="c.name">{{ c.name }}</b><small>{{ c.device }}</small>
            <em v-if="current === String(c.index)" class="sp-cur">Đang dùng</em></button>
        </div>
        <div v-else class="sp-empty">{{ webcams ? 'Trạm không thấy webcam nào. Kiểm tra cáp USB rồi đợi vài giây; chạy bằng Docker thì cần khởi động lại trạm sau khi cắm webcam mới lần đầu.' : 'Chưa nhận được danh sách webcam từ trạm (trạm chưa chạy hoặc bản cũ). Có thể nhập chỉ số thủ công bên dưới.' }}</div>
        <div class="sp-rtsp" style="margin-top:12px"><input v-model.trim="camIdx" inputmode="numeric" placeholder="Chỉ số /dev/videoN, ví dụ 2" @keyup.enter="/^\\d+$/.test(camIdx) && choose(camIdx)"><button type="button" :disabled="!/^\\d+$/.test(camIdx)" @click="choose(camIdx)">Dùng chỉ số này</button></div>
      </div>
      <div class="sp-body" v-else>
        <p class="sp-hint">Camera IP qua mạng (RTSP/HTTP). Ví dụ: <code>rtsp://admin:matkhau@192.168.1.64:554/Streaming/Channels/101</code></p>
        <div class="sp-rtsp"><input v-model.trim="rtsp" placeholder="rtsp://..." @keyup.enter="choose(rtsp)"><button class="primary" type="button" :disabled="!rtsp" @click="choose(rtsp)">Kết nối</button></div>
      </div>
    </div>
  </div>`,
  setup(props, { emit }) {
    const kind = sourceInfo(props.current).kind;
    const tab = ref(kind === "webcam" ? "webcam" : kind === "rtsp" ? "rtsp" : "file");
    const tabs = [{ id: "file", label: "Video tải lên", icon: MI.video }, { id: "webcam", label: "Webcam", icon: MI.webcam }, { id: "rtsp", label: "Camera IP", icon: MI.ipcam }];
    const videos = ref([]); const error = ref(""); const loopOpt = ref(!!props.loop);
    const uploading = ref(false); const progress = ref(0); const uploadName = ref(""); const dragOver = ref(false);
    const rtsp = ref(kind === "rtsp" ? props.current : "");
    const camList = computed(() => props.webcams || []);
    const camIdx = ref("");
    const load = async () => { try { videos.value = await api("/api/videos"); } catch (e) { error.value = e.message; } };
    const upload = (file) => {
      if (!file) return;
      error.value = ""; uploading.value = true; progress.value = 0; uploadName.value = file.name;
      const fd = new FormData(); fd.append("file", file);
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/videos");
      xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) progress.value = Math.round((ev.loaded / ev.total) * 100); };
      xhr.onload = async () => {
        uploading.value = false;
        if (xhr.status >= 200 && xhr.status < 300) {
          const v = JSON.parse(xhr.responseText);
          await load();
          choose(v.source_uri);
        } else {
          try { error.value = JSON.parse(xhr.responseText).detail; } catch (_) { error.value = "Tải lên thất bại (" + xhr.status + ")"; }
        }
      };
      xhr.onerror = () => { uploading.value = false; error.value = "Mất kết nối khi tải lên"; };
      xhr.send(fd);
    };
    const onPick = (ev) => upload(ev.target.files[0]);
    const onDrop = (ev) => { dragOver.value = false; upload(ev.dataTransfer.files[0]); };
    const remove = async (v) => {
      if (!confirm(`Xóa video "${v.title}"?`)) return;
      try { await api("/api/videos/" + encodeURIComponent(v.name), { method: "DELETE" }); await load(); } catch (e) { error.value = e.message; }
    };
    const choose = async (uri) => {
      if (!uri) return;
      error.value = "";
      try {
        await api(`/api/cameras/${encodeURIComponent(props.camera.camera_id)}/source`, { json: { source_uri: uri, loop: loopOpt.value } });
        emit("chosen", uri);
      } catch (e) { error.value = e.message; }
    };
    onMounted(load);
    return { tab, tabs, videos, error, loopOpt, uploading, progress, uploadName, dragOver, rtsp, camList, camIdx, onPick, onDrop, remove, choose, fmtSize, MI };
  },
};

// Cấu hình barrier: trạm gửi lệnh qua USB serial tới ESP32 (mở khi hợp lệ, đóng khi người đi khỏi / không hợp lệ)
const BARRIER_STATE = { open: "Đang mở", closed: "Đang đóng" };
function barrierChip(b) {
  if (!b || !b.enabled) return { tone: "off", text: "Barrier tắt" };
  if (!b.connected) return { tone: "bad", text: "Barrier mất kết nối" };
  return { tone: b.state === "open" ? "open" : "closed", text: "Barrier " + (BARRIER_STATE[b.state] || "").toLowerCase() };
}
const BarrierPanel = {
  props: ["camera", "status", "online"],
  emits: ["close"],
  template: `<div class="sp-backdrop" @click.self="$emit('close')">
    <div class="sp bp" role="dialog" aria-modal="true" aria-label="Cấu hình barrier">
      <header class="sp-head"><div><h2>Barrier · USB serial</h2><p>Trạm {{ camera ? camera.gate_name : '' }} gửi lệnh tới ESP32 qua cổng USB serial</p></div>
        <button class="sp-x" type="button" aria-label="Đóng" @click="$emit('close')" v-html="MI.close"></button></header>
      <div class="sp-body" v-if="cfg">
        <div class="bp-status" :class="'t-' + chip.tone">
          <span class="bp-dot"></span>
          <div><b>{{ !online ? 'Trạm nhận diện chưa chạy' : chip.text }}</b>
            <small v-if="status && status.port">Cổng {{ status.port }}</small>
            <small v-if="status && status.error" class="bp-err">{{ status.error }}</small>
            <small v-if="status && status.last && status.last.action">Lệnh gần nhất: <code>{{ status.last.cmd }}</code> · {{ status.last.reason }} · {{ new Date(status.last.at * 1000).toLocaleTimeString('vi-VN', { hour12: false }) }}</small></div>
          <span class="bp-test">
            <button type="button" :disabled="!cfg.enabled || busy" @click="cmd('open')">Mở thử</button>
            <button type="button" :disabled="!cfg.enabled || busy" @click="cmd('close')">Đóng</button>
          </span>
        </div>
        <label class="sp-check bp-on"><input type="checkbox" v-model="cfg.enabled"> <b>Bật điều khiển barrier</b></label>
        <div class="bp-grid">
          <label>Cổng serial
            <select v-model="cfg.port">
              <option value="auto">Tự động (cổng USB đầu tiên)</option>
              <option v-for="p in ports" :key="p.device" :value="p.device">{{ p.device }}{{ p.description ? ' · ' + p.description : '' }}</option>
              <option v-if="cfg.port !== 'auto' && !ports.some((p) => p.device === cfg.port)" :value="cfg.port">{{ cfg.port }} (không thấy)</option>
            </select></label>
          <label>Tốc độ (baud)
            <select v-model.number="cfg.baud"><option v-for="b in BAUDS" :key="b" :value="b">{{ b }}</option></select></label>
          <label>Lệnh mở<input v-model="cfg.open_cmd" placeholder="/o"></label>
          <label>Lệnh đóng<input v-model="cfg.close_cmd" placeholder="/close"></label>
          <label>Kết thúc dòng
            <select v-model="cfg.eol"><option value="lf">\\n (LF)</option><option value="crlf">\\r\\n (CRLF)</option><option value="none">Không có</option></select></label>
          <label>Đóng sau khi người đi khỏi (giây)<input type="number" min="0" step="0.5" v-model.number="cfg.close_delay_s"></label>
          <label>Mở tối đa (giây)<input type="number" min="5" step="5" v-model.number="cfg.max_open_s"></label>
          <label>Mở tay tự đóng sau (giây)<input type="number" min="1" step="1" v-model.number="cfg.manual_open_s"></label>
        </div>
        <label class="sp-check"><input type="checkbox" v-model="cfg.block_unknown"> Không mở khi mũ bảo hiểm / phương tiện "chưa rõ"</label>
        <ul class="bp-rules">
          <li class="ok"><b>Mở</b> khi khuôn mặt đã nhận diện và không vi phạm mũ bảo hiểm, phương tiện. Thầy cô / nhân viên luôn mở. Vi phạm đồng phục vẫn mở, chỉ ghi để chấm thi đua.</li>
          <li class="no"><b>Không mở</b> (gửi lệnh đóng) khi vi phạm mũ bảo hiểm hoặc phương tiện, hoặc chưa nhận diện được khuôn mặt.</li>
          <li><b>Đóng</b> sau khi người vừa kiểm tra đi khỏi chốt {{ cfg.close_delay_s }} giây.</li>
        </ul>
        <p v-if="error" class="sp-error">{{ error }}</p>
        <p v-if="saved" class="ok" style="margin:0">Đã lưu. Trạm áp dụng trong vài giây.</p>
        <div class="bp-actions"><button type="button" @click="$emit('close')">Đóng</button><button class="primary" type="button" :disabled="busy" @click="save">Lưu cấu hình</button></div>
      </div>
      <div class="sp-body" v-else><p class="sp-hint">{{ error || 'Đang tải…' }}</p></div>
    </div>
  </div>`,
  setup(props) {
    const cfg = ref(null); const error = ref(""); const saved = ref(false); const busy = ref(false);
    const BAUDS = [9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600];
    const base = () => `/api/cameras/${encodeURIComponent(props.camera.camera_id)}/barrier`;
    const ports = computed(() => (props.status && props.status.ports) || []);
    const chip = computed(() => barrierChip(props.status));
    const save = async () => {
      error.value = ""; saved.value = false; busy.value = true;
      try { cfg.value = (await api(base(), { method: "PUT", json: cfg.value })).config; saved.value = true; }
      catch (e) { error.value = e.message; } finally { busy.value = false; }
    };
    const cmd = async (action) => {
      error.value = ""; busy.value = true;
      try { await api(`${base()}/${action}`, { method: "POST" }); }
      catch (e) { error.value = e.message; } finally { busy.value = false; }
    };
    onMounted(async () => { try { cfg.value = (await api(base())).config; } catch (e) { error.value = e.message; } });
    return { cfg, error, saved, busy, BAUDS, ports, chip, save, cmd, MI };
  },
};

const MonitorView = {
  props: ["lastMessage", "user"],
  emits: ["open"],
  components: { ResultCard, SourcePicker, BarrierPanel },
  template: `<section class="mv" ref="root" :class="{ 'mv-fs': fs }">
    <div class="mv-main">
      <div class="mv-bar">
        <button class="mv-source" type="button" :disabled="!canControl" @click="picker = true" :title="canControl ? 'Đổi nguồn video' : 'Chỉ quản trị / nhân viên cổng được đổi nguồn'">
          <span class="mv-source-ico" v-html="src.icon"></span>
          <span class="mv-source-t"><small>Nguồn video</small><b>{{ src.label }}</b></span>
          <span class="mv-source-chev" v-if="canControl" v-html="MI.chevron"></span>
        </button>
        <select v-if="cameras.length > 1" v-model="camId" class="mv-cam-sel" aria-label="Chọn trạm" @change="saveCam">
          <option v-for="c in cameras" :key="c.camera_id" :value="c.camera_id">{{ c.gate_name }} · {{ c.camera_id }}</option></select>
        <span class="mv-status" :class="'s-' + status.tone"><i></i>{{ status.text }}</span>
        <span class="mv-spacer"></span>
        <button v-if="canControl" class="mv-tool mv-barrier" :class="'t-' + barrier.tone" type="button" title="Cấu hình barrier (USB serial tới ESP32)" @click="barrierOpen = true"><span v-html="MI.gate"></span>{{ barrier.text }}</button>
        <button v-if="canControl && src.kind === 'file' && station.online" class="mv-tool" type="button" title="Phát lại từ đầu" @click="replay"><span v-html="MI.replay"></span>Phát lại</button>
        <button class="mv-tool icon" type="button" :title="sound ? 'Tắt âm thanh cảnh báo' : 'Bật âm thanh cảnh báo (giọng đọc kết quả)'" @click="sound = !sound; sound && playCues(['chime_info'])" v-html="sound ? MI.bell : MI.bellOff"></button>
        <button class="mv-tool icon" type="button" :title="fs ? 'Thoát toàn màn hình' : 'Toàn màn hình'" @click="toggleFs" v-html="fs ? MI.shrink : MI.expand"></button>
      </div>

      <div class="mv-cam" :class="{ clickable: !online && canControl }" @click="!online && canControl && (picker = true)">
        <img v-if="online" :key="streamKey" class="mv-video" :src="'/api/cameras/' + encodeURIComponent(camId) + '/mjpeg?k=' + streamKey" alt="Hình trực tiếp từ trạm">
        <div v-else class="mv-empty">
          <span class="mv-empty-ico" v-html="src.kind === 'file' ? MI.video : MI.webcam"></span>
          <b>{{ empty.title }}</b><small>{{ empty.sub }}</small>
          <span class="mv-empty-act" v-if="canControl">
            <button v-if="empty.replay" class="primary" type="button" @click.stop="replay"><span v-html="MI.replay"></span>Phát lại</button>
            <button :class="empty.replay ? '' : 'primary'" type="button" @click.stop="picker = true"><span v-html="MI.upload"></span>Chọn nguồn / tải video lên</button>
          </span>
        </div>
        <template v-if="online">
          <span class="mv-live"><i></i>TRỰC TIẾP<small v-if="fps">{{ fps }} khung/giây</small></span>
          <span class="mv-lane" :class="'st-' + (laneState || 'idle')"><span class="mv-scan"></span>{{ LANE_STATE_TEXT[laneState] || LANE_STATE_TEXT.idle }}</span>
        </template>
        <Transition name="mv-banner">
          <div v-if="banner" :key="banner.event_id" class="mv-banner" :class="'b-' + banner.tone">
            <b>{{ banner.title }}</b><span v-if="banner.name">{{ banner.name }}</span><small>{{ banner.sub }}</small>
          </div>
        </Transition>
      </div>

      <div class="mv-kpis">
        <div class="mv-kpi"><span>Lượt kiểm tra hôm nay</span><b>{{ counts.total }}</b></div>
        <div class="mv-kpi k-pass"><span>Hợp lệ</span><b>{{ counts.pass }}</b><em>{{ pctOf(counts.pass) }}</em></div>
        <div class="mv-kpi k-fail"><span>Vi phạm</span><b>{{ counts.fail }}</b><em>{{ pctOf(counts.fail) }}</em></div>
        <div class="mv-kpi k-unknown"><span>Chưa nhận diện / cần xem lại</span><b>{{ counts.unknown }}</b><em>{{ pctOf(counts.unknown) }}</em></div>
      </div>
    </div>

    <aside class="mv-side">
      <section class="mv-panel">
        <h3>Kết quả nhận diện <small v-if="latest.length > 1">{{ latest.length }} người · cùng lượt</small></h3>
        <div v-if="!latest.length" class="mv-wait"><span class="mv-scan big"></span><b>Đang chờ học sinh qua trạm</b><small>Kết quả phân tích khuôn mặt, mũ bảo hiểm, phương tiện và đồng phục sẽ hiện tại đây</small></div>
        <div v-else class="mv-results">
          <TransitionGroup name="rk"><ResultCard v-for="e in latest" :key="e.event_id" :ev="e" :compact="latest.length > 1" @open="$emit('open', $event)"/></TransitionGroup>
        </div>
      </section>
      <section class="mv-panel mv-recent">
        <h3>Lượt gần đây <small>{{ history.length }}</small></h3>
        <div v-if="!history.length" class="mv-none">Chưa có lượt nào hôm nay</div>
        <ul v-else>
          <li v-for="e in history" :key="e.event_id">
            <button type="button" @click="$emit('open', e.event_id)">
              <img v-if="e.evidence && e.evidence.face_crop" :src="'/api/events/' + e.event_id + '/evidence/face_crop'" alt="" loading="lazy">
              <span v-else class="mv-noface">?</span>
              <span class="mv-r-t"><b>{{ e.person ? e.person.full_name : 'Chưa xác định danh tính' }}</b><small>{{ e.person && e.person.person_type === 'staff' ? 'Thầy cô · ' : e.person && e.person.class_name ? 'Lớp ' + e.person.class_name + ' · ' : '' }}{{ fmtTime(e.occurred_at) }}</small></span>
              <span class="mv-chip" :class="'c-' + verdictOf(e).tone">{{ verdictOf(e).title }}</span>
            </button>
          </li>
        </ul>
      </section>
    </aside>

    <BarrierPanel v-if="barrierOpen" :camera="cam" :status="station.barrier" :online="station.online" @close="barrierOpen = false"/>
    <SourcePicker v-if="picker" :camera="cam" :current="sourceUri" :loop="loop" :webcams="station.webcams" @close="picker = false" @chosen="onChosen"/>
  </section>`,
  setup(props) {
    const root = ref(null);
    const cameras = ref([]); const camId = ref("");
    const online = ref(false); const fps = ref(null); const laneState = ref("idle"); const streamKey = ref(1);
    const station = ref({ online: false }); const sourceUri = ref(""); const loop = ref(false);
    const latest = ref([]); const history = ref([]); const banner = ref(null);
    const counts = reactive({ total: 0, pass: 0, fail: 0, unknown: 0 });
    const fs = ref(false); const picker = ref(false); const barrierOpen = ref(false);
    const barrier = computed(() => barrierChip(station.value.online ? station.value.barrier : null));
    let soundSaved = "1";
    try { soundSaved = localStorage.getItem("checkin-mon-sound") ?? "1"; } catch (_) { /* bỏ qua */ }
    const sound = ref(soundSaved === "1");
    watch(sound, (v) => { try { localStorage.setItem("checkin-mon-sound", v ? "1" : "0"); } catch (_) { /* bỏ qua */ } });
    const canControl = computed(() => props.user && ["admin", "gate_staff"].includes(props.user.role));
    const cam = computed(() => cameras.value.find((c) => c.camera_id === camId.value) || null);
    const src = computed(() => sourceInfo(sourceUri.value, station.value.webcams));
    const pctOf = (n) => (counts.total ? Math.round((n / counts.total) * 100) + "%" : "");

    // Trạng thái tổng hợp của trạm + nguồn, hiện trên thanh công cụ và khung camera khi chưa có hình
    const status = computed(() => {
      const st = station.value;
      if (!cameras.value.length) return { tone: "off", text: "Chưa khai báo camera" };
      if (!st.online) return { tone: "off", text: "Trạm nhận diện chưa chạy" };
      if (online.value) return { tone: "live", text: "Đang phân tích trực tiếp" };
      if (st.state === "starting" || (st.state === "playing" && !online.value)) return { tone: "busy", text: "Đang mở nguồn video…" };
      if (st.state === "ended") return { tone: "idle", text: "Đã phát hết video" };
      if (st.state === "error") return { tone: "err", text: "Lỗi nguồn video" };
      return { tone: "idle", text: "Chưa chọn nguồn" };
    });
    const empty = computed(() => {
      const st = station.value;
      if (!cameras.value.length) return { title: "Chưa khai báo camera", sub: "Thêm camera ở trang Lớp & camera" };
      if (!st.online) return { title: "Trạm nhận diện chưa chạy", sub: "Khởi động trạm: docker compose up -d station" };
      if (st.state === "error") return { title: "Không mở được nguồn video", sub: st.error || "Kiểm tra lại camera hoặc chọn nguồn khác" };
      if (st.state === "ended") return { title: "Video đã phát xong", sub: "Phát lại hoặc chọn nguồn khác để tiếp tục phân tích", replay: src.value.kind === "file" };
      if (st.state === "starting" || st.state === "playing") return { title: "Đang mở nguồn video…", sub: src.value.label };
      return { title: "Chưa chọn nguồn video", sub: "Bấm để chọn webcam, camera IP hoặc tải video lên" };
    });

    const count = (e) => {
      const t = verdictOf(e).tone;
      counts.total += 1;
      counts[t === "fail" ? "fail" : t === "pass" ? "pass" : "unknown"] += 1;
    };
    let bannerTimer = null;
    const push = (e) => {
      if (camId.value && e.camera_id !== camId.value) return;
      if (history.value.some((h) => h.event_id === e.event_id)) return;
      history.value = [e, ...history.value].slice(0, 30);
      count(e);
      // Cùng một lượt (xe chở nhiều người) thì gom lại; lượt mới thì thay
      const visit = ((e.observations || {}).lane || {}).visit;
      const same = latest.value.length && visit != null && ((latest.value[0].observations || {}).lane || {}).visit === visit;
      latest.value = same ? [...latest.value, e].sort((a, b) => (((a.observations || {}).lane || {}).rider || 0) - (((b.observations || {}).lane || {}).rider || 0)) : [e];
      const v = verdictOf(e);
      const who = e.person ? e.person.full_name + (e.person.class_name ? " · " + e.person.class_name : "") : "";
      banner.value = { event_id: e.event_id, tone: v.tone, title: v.title, name: who, sub: v.sub };
      clearTimeout(bannerTimer); bannerTimer = setTimeout(() => (banner.value = null), 4500);
      if (sound.value) announceVisit(e);
    };

    watch(() => props.lastMessage, (m) => {
      if (!m) return;
      if (m.type === "event") push(m.data);
      else if (m.type === "lane_state" && m.data.camera_id === camId.value) laneState.value = m.data.state;
      else if (m.type === "event_updated") {
        const up = (arr) => arr.map((x) => (x.event_id === m.data.event_id ? m.data : x));
        history.value = up(history.value); latest.value = up(latest.value);
      } else if (m.type === "camera" && m.data.camera_id === camId.value) { sourceUri.value = m.data.source_uri; loop.value = m.data.loop; }
      else if (m.type === "gateway" && (m.data.camera_ids || []).includes(camId.value)) station.value = { online: true, ...m.data.station };
    });

    const loadToday = async () => {
      if (!camId.value) return;
      try {
        const r = await api("/api/events?" + qs({ day: todayStr(), camera_id: camId.value, limit: 1000 }));
        Object.assign(counts, { total: 0, pass: 0, fail: 0, unknown: 0 });
        r.items.forEach(count);
        history.value = r.items.slice(0, 30);
      } catch (_) { /* bỏ qua */ }
    };
    let liveTimer = null; let wasOnline = false; let alive = true;
    const pollLive = async () => {
      if (camId.value) {
        try {
          const s = await api(`/api/cameras/${encodeURIComponent(camId.value)}/live`);
          online.value = s.online; fps.value = s.fps ? Math.round(s.fps) : null;
          station.value = s.station || { online: false }; sourceUri.value = s.source_uri; loop.value = s.loop;
          if (s.online && s.state) laneState.value = s.state;
          if (s.online && !wasOnline) streamKey.value += 1;  // có lại hình: mở lại luồng MJPEG
          wasOnline = s.online;
        } catch (_) { online.value = false; wasOnline = false; }
      }
      if (alive) liveTimer = setTimeout(pollLive, 1500);
    };
    const replay = async () => {
      try { await api(`/api/cameras/${encodeURIComponent(camId.value)}/source`, { json: { source_uri: sourceUri.value, loop: loop.value } }); station.value = { ...station.value, state: "starting" }; }
      catch (e) { alert(e.message); }
    };
    const onChosen = (uri) => { picker.value = false; sourceUri.value = uri; station.value = { ...station.value, state: "starting" }; online.value = false; latest.value = []; };
    const saveCam = () => { try { localStorage.setItem("checkin-mon-cam", camId.value); } catch (_) { /* bỏ qua */ } };
    watch(camId, () => { latest.value = []; wasOnline = false; loadToday(); });

    const onFs = () => { fs.value = document.fullscreenElement === root.value; };
    const toggleFs = async () => {
      if (sound.value) chime("info");  // thao tác người dùng: mở khóa âm thanh của trình duyệt
      try { if (document.fullscreenElement) await document.exitFullscreen(); else await root.value.requestFullscreen(); } catch (_) { /* không hỗ trợ */ }
    };
    onMounted(async () => {
      document.addEventListener("fullscreenchange", onFs);
      try {
        cameras.value = await api("/api/cameras");
        let saved = "";
        try { saved = localStorage.getItem("checkin-mon-cam") || ""; } catch (_) { /* bỏ qua */ }
        // Ưu tiên: camera đã chọn lần trước > camera có trạm đang chạy > camera chế độ chốt > camera đang bật
        let withStation = null;
        if (!cameras.value.some((c) => c.camera_id === saved)) {
          for (const c of cameras.value) {
            try { if ((await api(`/api/cameras/${encodeURIComponent(c.camera_id)}/live`)).station.online) { withStation = c; break; } } catch (_) { /* bỏ qua */ }
          }
        }
        const pick = cameras.value.find((c) => c.camera_id === saved) || withStation
          || cameras.value.find((c) => c.is_active && (c.config || {}).mode === "lane")
          || cameras.value.find((c) => c.is_active) || cameras.value[0];
        if (pick) camId.value = pick.camera_id;
      } catch (_) { /* bỏ qua */ }
      pollLive();
    });
    onUnmounted(() => { alive = false; clearTimeout(liveTimer); clearTimeout(bannerTimer); document.removeEventListener("fullscreenchange", onFs); });
    return { root, cameras, camId, cam, online, fps, laneState, streamKey, station, sourceUri, loop, latest, history, banner, counts, fs, picker, sound, barrierOpen, barrier,
      canControl, src, status, empty, pctOf, replay, onChosen, saveCam, toggleFs, verdictOf, fmtTime, MI, LANE_STATE_TEXT };
  },
};

const VIEW_ROLES = ["admin", "gate_staff", "viewer"];
const TABS = [
  { id: "monitor", label: "Giám sát", roles: VIEW_ROLES },
  { id: "live", label: "Tổng quan", roles: VIEW_ROLES },
  { id: "search", label: "Tra cứu", roles: VIEW_ROLES },
  { id: "attendance", label: "Điểm danh", roles: VIEW_ROLES },
  { id: "stats", label: "Thống kê", roles: VIEW_ROLES },
  { id: "persons", label: "Hồ sơ học sinh", roles: VIEW_ROLES },
  { id: "enroll", label: "Đăng ký FaceID", roles: ["admin"] },
  { id: "faceid", label: "Khuôn mặt trong video", roles: ["admin"] },
  // Cấu hình hệ thống: chỉ quản trị viên
  { id: "catalog", label: "Lớp & camera", roles: ["admin"] },
  { id: "policy", label: "Cấu hình luật", roles: ["admin"] },
  { id: "sync", label: "Đồng bộ", roles: ["admin"] },
  { id: "users", label: "Tài khoản", roles: ["admin"] },
];

const App = {
  components: { MonitorView, EnrollStation, FaceIdView, LiveView, SearchView, AttendanceView, StatsView, PersonsView, CatalogView, PolicyView, SyncView, UsersView, EventDetail },
  template: `
  <div v-if="ready && !user" class="login-wrap">
    <div class="login">
      <div class="login-brand"><span class="logo" v-html="ICONS.gate"></span><div><b>{{ BRAND.name }}</b><div class="small">{{ BRAND.tagline }}</div></div></div>
      <label>Tên đăng nhập<input v-model="login.username" placeholder="Tên đăng nhập" autofocus></label>
      <label>Mật khẩu<input v-model="login.password" type="password" placeholder="Mật khẩu" @keyup.enter="doLogin"></label>
      <button class="primary" @click="doLogin" style="width:100%">Đăng nhập</button>
      <p class="error" v-if="error">{{ error }}</p>
    </div>
  </div>
  <div v-if="user" class="shell">
    <a class="skip" href="#main">Bỏ qua, tới nội dung chính</a>
    <header class="topnav">
      <div class="barin">
        <span class="brand"><span class="logo" v-html="ICONS.gate"></span><span class="brand-t"><b>{{ BRAND.name }}</b><small>{{ BRAND.tagline }}</small></span></span>
        <nav aria-label="Điều hướng chính"><ul>
          <li v-for="it in navItems" :key="it.key" :class="{ grp: it.items, 'grp-on': it.items && it.items.some((x) => x.id === tab) }">
            <a v-if="!it.items" :href="'#' + it.t.id" :aria-current="tab === it.t.id ? 'page' : null">{{ it.t.label }}</a>
            <template v-else>
              <button type="button" class="grp-btn" @click.stop="openGrp = openGrp === it.key ? '' : it.key" :aria-expanded="openGrp === it.key" :aria-current="it.items.some((x) => x.id === tab) ? 'page' : null">{{ it.label }} <span class="grp-caret">▾</span></button>
              <ul class="grp-menu" v-show="openGrp === it.key"><li v-for="x in it.items" :key="x.id"><a :href="'#' + x.id" :class="{ cur: tab === x.id }" @click="openGrp = ''">{{ x.label }}</a></li></ul>
            </template>
          </li>
        </ul></nav>
        <div class="bar-right">
          <button class="bar-btn" type="button" @click="toggleTheme" :title="theme === 'dark' ? 'Chuyển sang giao diện sáng' : 'Chuyển sang giao diện tối'">
            <span class="ico" v-html="theme === 'dark' ? ICONS.sun : ICONS.moon"></span><span class="lbl">{{ theme === 'dark' ? 'Sáng' : 'Tối' }}</span></button>
          <span class="who"><b>{{ user.username }}</b> · {{ ROLES[user.role] }}</span>
          <button class="bar-btn" type="button" @click="logout" :title="'Đăng xuất ' + user.username + ' (' + ROLES[user.role] + ')'">Đăng xuất</button>
        </div>
      </div>
    </header>
    <main id="main" tabindex="-1" :class="{ 'main-mon': tab === 'monitor' }">
    <div class="pagehead" v-if="tab !== 'live' && tab !== 'monitor'"><div><h1>{{ (tabs.find(t => t.id === tab) || {}).label }}</h1><p class="sub">{{ todayText }}</p></div></div>
      <MonitorView v-if="tab==='monitor'" :lastMessage="lastMessage" :user="user" @open="openEvent"/>
      <LiveView v-if="tab==='live'" :user="user" :lastMessage="lastMessage" @open="openEvent"/>
      <SearchView v-if="tab==='search'" @open="openEvent"/>
      <AttendanceView v-if="tab==='attendance'" @open="openEvent"/>
      <StatsView v-if="tab==='stats'"/>
      <PersonsView v-if="tab==='persons'" :user="user" @open="openEvent"/>
      <EnrollStation v-if="tab==='enroll'" :user="user" :lastMessage="lastMessage"/>
      <FaceIdView v-if="tab==='faceid'" :user="user" :lastMessage="lastMessage" @open="openEvent"/>
      <CatalogView v-if="tab==='catalog'" :user="user"/>
      <PolicyView v-if="tab==='policy'" :user="user"/>
      <SyncView v-if="tab==='sync'" :user="user" :lastMessage="lastMessage"/>
      <UsersView v-if="tab==='users'"/>
    </main>
    <Transition name="drawer"><EventDetail v-if="detailId" :key="detailId" :eventId="detailId" :user="user" @close="detailId=null"/></Transition>
    <div class="toasts" aria-live="polite" v-if="tab !== 'monitor'">
      <TransitionGroup name="toast">
        <button v-for="t in toasts" :key="t.id" class="toast" :class="t.kind" type="button" @click="openEvent(t.eventId)">
          <b>{{ t.title }}</b><small>{{ t.sub }}</small>
        </button>
      </TransitionGroup>
    </div>
  </div>`,
  setup() {
    const user = ref(null); const ready = ref(false); const error = ref("");
    const login = reactive({ username: "", password: "" });
    const tab = ref(location.hash.slice(1) || "monitor");
    const detailId = ref(null); const lastMessage = ref(null);
    const toasts = ref([]);
    let toastSeq = 0;
    watch(lastMessage, (m) => {
      if (!m || m.type !== "event") return;
      const e = m.data;
      const fail = (e.violations || []).some((v) => v.result === "fail");
      const t = { id: ++toastSeq, eventId: e.event_id, kind: fail ? "bad" : e.face_status === "pass" ? "ok" : "warn",
        title: e.person ? e.person.full_name : "Người chưa xác định",
        sub: `${fmtTime(e.occurred_at)} · ${e.camera_id}${fail ? " · có vi phạm" : ""}` };
      toasts.value = [t, ...toasts.value].slice(0, 4);
      setTimeout(() => (toasts.value = toasts.value.filter((x) => x.id !== t.id)), 4000);
    });
    let es = null;
    const tabs = computed(() => (user.value ? TABS.filter((t) => t.roles.includes(user.value.role)) : []));
    // Thanh menu: các trang chính đứng riêng, trang quản lý gom vào hai nhóm xổ xuống
    const GROUPS = [
      { key: "hs", label: "Học sinh", ids: ["persons", "enroll", "faceid"] },
      { key: "sys", label: "Hệ thống", ids: ["catalog", "policy", "sync", "users"] },
    ];
    const openGrp = ref("");
    window.addEventListener("click", () => (openGrp.value = ""));
    window.addEventListener("keydown", (ev) => { if (ev.key === "Escape") openGrp.value = ""; });
    const navItems = computed(() => {
      const items = []; const done = new Set();
      for (const t of tabs.value) {
        const g = GROUPS.find((x) => x.ids.includes(t.id));
        if (!g) items.push({ key: t.id, t });
        else if (!done.has(g.key)) {
          done.add(g.key);
          items.push({ key: g.key, label: g.label, items: tabs.value.filter((x) => g.ids.includes(x.id)) });
        }
      }
      return items;
    });
    let saved = null;
    try { saved = localStorage.getItem("checkin-theme"); } catch (_) { /* không có localStorage */ }
    const theme = ref(saved || "light");
    const applyTheme = () => document.documentElement.setAttribute("data-theme", theme.value);
    applyTheme();
    const toggleTheme = () => {
      theme.value = theme.value === "dark" ? "light" : "dark";
      applyTheme();
      try { localStorage.setItem("checkin-theme", theme.value); } catch (_) { /* bỏ qua */ }
    };
    const todayText = new Date().toLocaleDateString("vi-VN", { weekday: "long", day: "2-digit", month: "2-digit", year: "numeric" });
    const connectSSE = () => {
      if (es) es.close();
      es = new EventSource("/api/stream");
      es.onopen = () => (lastMessage.value = { type: "_status", data: true });
      es.onerror = () => (lastMessage.value = { type: "_status", data: false });
      es.onmessage = (m) => { try { lastMessage.value = JSON.parse(m.data); } catch (_) { /* bỏ qua */ } };
    };
    const afterLogin = (u) => {
      user.value = u;
      if (!tabs.value.find((t) => t.id === tab.value)) tab.value = tabs.value[0].id;
      connectSSE();
    };
    const doLogin = async () => {
      error.value = "";
      try { const r = await api("/api/auth/login", { json: { ...login } }); afterLogin(r.user); login.password = ""; }
      catch (e) { error.value = e.message; }
    };
    const logout = async () => { await api("/api/auth/logout", { method: "POST" }); if (es) es.close(); user.value = null; };
    // Trang không thuộc quyền của vai trò hiện tại -> quay về trang đầu tiên được phép
    const goTab = () => {
      const want = location.hash.slice(1) || "monitor";
      if (!user.value || tabs.value.some((t) => t.id === want)) { tab.value = want; return; }
      tab.value = tabs.value[0].id;
      history.replaceState(null, "", "#" + tab.value);
    };
    window.addEventListener("hashchange", goTab);
    watch(tab, () => (detailId.value = null));  // đổi trang thì đóng ngăn chi tiết sự kiện
    window.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && detailId.value) detailId.value = null; });
    window.addEventListener("unauthorized", () => { if (es) es.close(); user.value = null; });
    onMounted(async () => {
      try { afterLogin(await api("/api/auth/me")); } catch (_) { /* chưa đăng nhập */ }
      ready.value = true;
    });
    return { user, ready, error, login, tab, tabs, navItems, openGrp, doLogin, logout, detailId, lastMessage, openEvent: (id) => (detailId.value = id), ROLES, ICONS, BRAND, theme, toggleTheme, todayText, toasts };
  },
};

createApp(App).mount("#app");
