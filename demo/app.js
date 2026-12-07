(function () {
  "use strict";

  var DATA = window.SHOTPLAN_DEMO;
  if (!DATA) {
    document.getElementById("view").textContent = "缺少 demo/data.js";
    return;
  }

  var scenarios = DATA.scenarios;
  var state = { id: "standard", provider: "good" };

  var ACTIVITY = {
    makeup: "妆造",
    shoot: "拍摄",
    travel: "转场",
    meal: "用餐",
    break: "休息",
    other: "其他"
  };
  var PROVIDER = {
    good: { label: "规则 Agent", note: "按 16 条规则生成；离线模式下它是上限参考，不是模型效果宣传。" },
    naive: { label: "对照基线", note: "故意忽略时间、转场、预算与地点白名单，用来看校验器能否抓到不可执行方案。" }
  };

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function el(id) { return document.getElementById(id); }
  function current() { return scenarios[state.id]; }
  function run() { return current().runs[state.provider]; }

  function scoreText(value) {
    if (value == null) return "—";
    return (Number(value) * 100).toFixed(1) + " 分";
  }

  function costText(value) {
    if (value == null) return "—";
    return "¥" + Number(value).toLocaleString("zh-CN");
  }

  function statusOf(item) {
    if (item.status === "infeasible") return { text: "已拒绝", cls: "bad" };
    if (item.hard_pass) return { text: "硬约束通过", cls: "good" };
    return { text: "发现问题", cls: "bad" };
  }

  function renderControls() {
    el("scenarios").innerHTML = Object.keys(scenarios).map(function (id) {
      var item = scenarios[id];
      var active = id === state.id ? " active" : "";
      return '<button class="scenario' + active + '" data-scenario="' + esc(id) + '">' +
        esc(item.label) + "<small>" + (item.runs.good && item.runs.good.status === "infeasible"
          ? "结构化拒绝" : "可执行方案") + "</small></button>";
    }).join("");

    var available = current().runs;
    el("providers").innerHTML = ["good", "naive"].map(function (id) {
      var enabled = Boolean(available[id]);
      var active = id === state.provider && enabled ? " active" : "";
      return '<button class="' + active + '" data-provider="' + id + '"' +
        (enabled ? "" : " disabled") + ">" + esc(PROVIDER[id].label) + "</button>";
    }).join("");

    el("provider-note").textContent = PROVIDER[state.provider].note;
    el("brief").textContent = current().brief;
  }

  function renderSummary(item) {
    var status = statusOf(item);
    var plan = item.plan || {};
    var request = item.request || {};
    var budget = request.budget_cny;
    var slots = plan.slots || [];
    var issues = item.issues || [];

    var hard = issues.filter(function (i) { return i.severity === "hard"; }).length;
    var soft = issues.length - hard;

    var costSub = budget != null ? "预算 " + costText(budget) : "总花费";
    var issueSub = item.status === "infeasible"
      ? "生成前拒绝，不硬凑"
      : hard + " 硬 / " + soft + " 软";

    el("summary").innerHTML =
      '<div class="stat"><div class="label">运行状态</div>' +
      '<div class="value ' + status.cls + '">' + status.text + "</div>" +
      '<div class="sub">' + esc(item.provider || "mock") + "</div></div>" +
      '<div class="stat"><div class="label">校验评分</div>' +
      '<div class="value">' + scoreText(item.score) + "</div>" +
      '<div class="sub">满分 100 分</div></div>' +
      '<div class="stat"><div class="label">总花费</div>' +
      '<div class="value">' + (item.status === "infeasible" ? "—" : costText(plan.total_cost_cny)) + "</div>" +
      '<div class="sub">' + esc(costSub) + "</div></div>" +
      '<div class="stat"><div class="label">问题</div>' +
      '<div class="value ' + (hard ? "bad" : "good") + '">' + issues.length + "</div>" +
      '<div class="sub">' + esc(issueSub) + "</div></div>" + fragilityCard(item);

    return slots;
  }

  // The radius is a diagnosis, not a grade: the offline planner packs every
  // block back-to-back, so 0 is the expected answer until someone spends
  // shooting time on headroom.
  function fragilityCard(item) {
    var f = item.fragility;
    if (!f || !f.hard_pass) return "";
    var radius = f.radius_minutes == null ? "∞" : f.radius_minutes;
    var sub = f.weakest ? "再晚 " + f.weakest.breaks_at + " 分破 " + f.weakest.rule_code : "无环节受时间约束";
    return '<div class="stat"><div class="label">鲁棒半径</div>' +
      '<div class="value ' + (f.radius_minutes > 0 ? "good" : "warn") + '">' + esc(radius) + " 分</div>" +
      '<div class="sub">' + esc(sub) + "</div></div>";
  }

  function renderFaults(item) {
    var f = item.faults;
    if (!f || !f.hard_pass || !f.points.length) return "";
    var rows = f.points.map(function (point) {
      if (point.single_point) {
        return "<p><b>" + esc(point.location_id) + "</b> 无替代：" + esc(point.reason) + "</p>";
      }
      var note = "→ " + esc(point.substitute);
      if (point.shift_minutes) note += "，顺延 " + esc(point.shift_minutes) + " 分";
      if (point.extra_cost_cny) note += "，" + (point.extra_cost_cny > 0 ? "多花 " : "省下 ") +
        Math.abs(point.extra_cost_cny) + " 元";
      return "<p>" + (point.match === "same" ? "✓ " : "⚠ ") + "<b>" + esc(point.location_id) +
        "</b> " + note + "</p>";
    }).join("");
    return '<div class="section-title"><h3>单点故障</h3><span>无替代 ' +
      esc(f.single_point_count) + " 处</span></div><div class=\"issues\"><p>关掉一个地点，" +
      "这份方案还有没有救：同用途替代 " + esc(f.same_match_count) + " ｜ 仅属性相近 " +
      esc(f.weak_match_count) + "</p>" + rows + "</div>";
  }

  function renderRecovery(item) {
    var r = item.recovery;
    if (!r || !r.hard_pass || !r.point_count) return "";
    var worst = r.worst || {};
    return '<div class="section-title"><h3>可修复余量</h3><span>不重排 ' +
      esc(r.radius) + " → 重排 " + esc(r.repairable_radius) + " 分</span></div>" +
      '<div class="issues"><p>「延误几分钟就崩」是悲观的数：允许重排时 ' +
      esc(r.improved_count) + "/" + esc(r.point_count) + " 处衔接能改善，提升中位 " +
      esc(r.gain_median) + ' 分钟。</p>' +
      '<p>最弱环节 <b>' + esc(worst.label || "—") + "</b>：不重排 " + esc(worst.frozen) +
      " 分，重排后 " + esc(worst.repairable) + " 分。收尾块没有修复空间——能缩短的只有它自己。</p>" +
      '<p class="hint">代价记的是拍摄时长：多扛一分钟，就少拍一分钟。</p></div>';
  }

  function renderSimulation(item) {
    var sim = item.simulation;
    if (!sim || !sim.trials) return "";
    var a = sim.assumptions || {};
    return '<div class="section-title"><h3>交付率</h3><span>' + esc(sim.trials) + ' 轮</span></div>' +
      '<div class="issues"><p><b>' + esc((sim.p_delivered * 100).toFixed(1)) +
      '%</b> 完好交付；' + esc(sim.degraded) + " 轮降级、" + esc(sim.failed) + " 轮失败。</p>" +
      "<p>假设世界：延误 " + esc(Math.round((a.delay_probability || 0) * 100)) + "%（" +
      esc((a.delay_minutes || [0, 0])[0]) + "–" + esc((a.delay_minutes || [0, 0])[1]) +
      " 分钟）、闭馆 " + esc(Math.round((a.closure_probability || 0) * 100)) + "%。</p>" +
      '<p class="hint">这是假设，不是测量：只用来比较方案，不要外推到真实世界。</p></div>';
  }

  function renderBooking(item) {
    var b = item.booking;
    if (!b || !b.points.length) return "";
    var rows = b.points.map(function (option) {
      if (!option.achievable) return "<p>✗ " + esc(option.target) + " 分钟：" + esc(option.note) + "</p>";
      var paid = option.added_minutes ? "多订 " + esc(option.added_minutes) + " 分钟" : "当前预约内就有";
      return "<p>✓ " + esc(option.target) + " 分钟容错 → 订 " + esc(option.required_hours) +
        " 小时（" + paid + "），得分 " + esc(Number(option.score).toFixed(3)) + "</p>";
    }).join("");
    return '<div class="section-title"><h3>时间报价</h3><span>不砍拍摄，纯靠多订</span></div>' +
      '<div class="issues"><p>当前预约 ' + esc(b.current_hours) + ' 小时。容错有两种付法：' +
      "少拍，或者多订。这里的价格只算时间。</p>" + rows + "</div>";
  }

  function renderFragility(item) {
    var f = item.fragility;
    if (!f || !f.hard_pass) return "";
    var lines = [];
    lines.push("<p>任一时间块延时超过 <b>" + esc(f.radius_minutes) +
      " 分钟</b>，就会有一条硬约束被击穿。结构上限 " + esc(f.spare_minutes) +
      " 分钟（预约本身还剩的可分配时间），零容错衔接 " + esc(f.zero_slack_count) + " 处。</p>");
    if (f.weakest) {
      lines.push("<p>最脆弱环节：<b>" + esc(f.weakest.label) + "</b>，再晚 " +
        esc(f.weakest.breaks_at) + " 分钟即触发 <code>" + esc(f.weakest.rule_code) + "</code>。</p>");
    }
    lines.push("<p class=\"hint\">" + (f.verified
      ? "每个 δ 都在真校验器上复核过：δ 通过、δ+1 必须失败。"
      : "证书未复核，这个数只能当参考。") + "</p>");
    return '<div class="section-title"><h3>鲁棒半径</h3><span>' +
      (f.verified ? "见证已复核" : "未复核") + "</span></div><div class=\"issues\">" +
      lines.join("") + "</div>";
  }

  function renderTimeline(item) {
    var slots = item.plan.slots || [];
    if (!slots.length) return "";
    var html = '<div class="section-title"><h3>方案时间轴</h3><span>' +
      slots.length + " 个时间块</span></div><div class=\"timeline\">";
    slots.forEach(function (slot) {
      var activity = slot.activity || "other";
      html += '<div class="slot">' +
        '<div class="slot-time">' + esc(slot.start) + " – " + esc(slot.end) + "</div>" +
        '<div><div class="slot-title">' + esc(slot.label) +
        '<span class="tag ' + esc(activity) + '">' + esc(ACTIVITY[activity] || activity) + "</span></div>" +
        '<div class="slot-notes">' + esc(slot.notes || "") +
        (slot.location_id ? " · " + esc(slot.location_id) : "") + "</div></div>" +
        '<div class="slot-cost">' + costText(slot.cost_cny) +
        "<small>" + esc(slot.source_refs && slot.source_refs.length ? "有引用" : "无引用") +
        "</small></div></div>";
    });
    return html + "</div>";
  }

  function renderIssues(item) {
    var issues = item.issues || [];
    if (item.status === "infeasible") return "";
    var body = issues.length
      ? issues.map(function (issue) {
          return '<div class="issue ' + esc(issue.severity) + '">' +
            '<div class="issue-head"><code>' + esc(issue.code) + "</code>" +
            "<span>" + (issue.severity === "hard" ? "硬约束" : "软约束") + "</span></div>" +
            "<p>" + esc(issue.message) + "</p>" +
            (issue.suggestion ? '<p class="suggestion">建议：' + esc(issue.suggestion) + "</p>" : "") +
            "</div>";
        }).join("")
      : '<div class="issue"><div class="issue-head"><code style="color:var(--good);background:var(--good-soft)">ALL_CLEAR</code>' +
        "<span>没有发现问题</span></div><p>这份方案通过了全部硬约束，也没有软扣分项。</p></div>";
    return '<div class="section-title"><h3>校验报告</h3><span>' + issues.length +
      " 条</span></div><div class=\"issues\">" + body + "</div>";
  }

  function renderInfeasible(item) {
    var f = item.feasibility || {};
    var reasons = f.reasons || [];
    var minimums = f.minimums || {};
    var chips = [];
    if (minimums.min_budget_cny != null) chips.push("最低预算 ¥" + minimums.min_budget_cny);
    if (minimums.min_hours != null) chips.push("最短 " + minimums.min_hours + " 小时");
    if (minimums.min_styling_cny != null) chips.push("最简妆造 ¥" + minimums.min_styling_cny);

    var body = '<div class="infeasible"><h3>需求不可满足，已停止生成</h3>' +
      "<p>" + esc(f.headline || "当前条件无法生成可执行方案。") + "</p>";
    if (reasons.length) {
      body += '<ul class="reasons">' + reasons.map(function (reason) {
        return "<li><b>" + esc(reason.message) + "</b>" +
          (reason.shortfall ? " · " + esc(reason.shortfall) : "") +
          (reason.suggestion ? "<br>建议：" + esc(reason.suggestion) : "") + "</li>";
      }).join("") + "</ul>";
    }
    if (chips.length) {
      body += '<div class="minimums">' + chips.map(function (text) {
        return "<span>" + esc(text) + "</span>";
      }).join("") + "</div>";
    }
    return body + "</div>";
  }

  function renderPlanMeta(item) {
    var plan = item.plan || {};
    var styling = plan.styling || {};
    var alternatives = plan.alternatives || [];
    var assumptions = plan.assumptions || [];
    if (!styling.name && !alternatives.length && !assumptions.length) return "";
    var html = '<div class="section-title"><h3>方案说明</h3><span>来自同一份输出</span></div><dl class="kv">';
    if (styling.name) {
      html += "<div><dt>妆造</dt><dd>" + esc(styling.name) +
        (styling.makeup_minutes ? " · 妆发 " + styling.makeup_minutes + " 分钟" : "") + "</dd></div>";
    }
    if (alternatives.length) {
      html += "<div><dt>备选</dt><dd>" + alternatives.length + " 个</dd></div>";
    }
    if (assumptions.length) {
      html += "<div><dt>假设</dt><dd>" + assumptions.length + " 条</dd></div>";
    }
    return html + "</dl>";
  }

  function render() {
    var item = run();
    if (!item) {
      el("view").innerHTML = "";
      return;
    }
    renderControls();
    var slots = renderSummary(item);
    var html = item.status === "infeasible" ? renderInfeasible(item) : renderTimeline(item) + renderIssues(item);
    html += renderFragility(item);
    html += renderFaults(item);
    html += renderRecovery(item);
    html += renderBooking(item);
    html += renderSimulation(item);
    html += renderPlanMeta(item);
    el("view").innerHTML = html || (slots.length ? "" : '<p class="hint">这份结果没有时间块。</p>');
  }

  document.addEventListener("click", function (event) {
    var scenario = event.target.closest("[data-scenario]");
    if (scenario) {
      state.id = scenario.getAttribute("data-scenario");
      var runs = current().runs;
      if (!runs[state.provider]) state.provider = "good";
      render();
      return;
    }
    var provider = event.target.closest("[data-provider]");
    if (provider && !provider.disabled) {
      state.provider = provider.getAttribute("data-provider");
      render();
    }
  });

  render();
})();
