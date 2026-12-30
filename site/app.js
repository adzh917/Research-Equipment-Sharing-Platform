
"use strict";

const main = document.querySelector("#main");
const dialog = document.querySelector("#dialog");
const header = document.querySelector("#header");
const weekdays = ["周一","周二","周三","周四","周五","周六","周日"];
const labels = {
    user:"普通用户", unit:"管理单位", admin:"主管部门", pending:"待审核", approved:"已通过",
    rejected:"已拒绝", completed:"已完成", cancelled:"已取消", published:"已发布",
    superseded:"已更新", expired:"已过期", local:"本平台", national:"国家平台"
};
const icons = {microscope:"⌕",analysis:"◈",materials:"⬡",biology:"✣",measure:"⊞",compute:"▤"};
const photos = {microscope:"analysis",analysis:"microscope",biology:"analysis"};
const state = {me:null, meta:null, filter:{}, generation:0, selection:null, catalogPage:1, bookingPage:1, utilization:{}, bookingDraft:null};
let toastTimer;

const esc = (value = "") => String(value ?? "").replace(/[&<>"']/g, chr => (
    {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[chr]
));
const showDate = text => text ? esc(text.replace("T"," ")) : "—";
const dateAfter = (base, days) => {
    const date = new Date(base.slice(0,10) + "T00:00:00Z");
    date.setUTCDate(date.getUTCDate() + days);
    return date.toISOString().slice(0,10);
};
const qs = data => new URLSearchParams(Object.entries(data).filter(([,v]) => v !== "")).toString();
const status = (value, name) => `<span class="pill ${esc(value)}">${esc(name || labels[value] || value)}</span>`;
const empty = (title, body = "") => `<div class="empty"><strong>${esc(title)}</strong>${body ? `<p>${esc(body)}</p>` : ""}</div>`;
const tabs = (items, current) => `<div class="tabs">${items.map(([href,label]) =>
    `<a href="#${href}" class="${href === current ? "selected" : ""}">${label}</a>`).join("")}</div>`;
const opt = (items, current, placeholder) => (placeholder ? `<option value="">${esc(placeholder)}</option>` : "") +
    items.map(([value,label]) => `<option value="${esc(value)}" ${String(value) === String(current) ? "selected" : ""}>${esc(label)}</option>`).join("");
const heroIcon = `<span class="brand-mark" aria-hidden="true"><i></i><i></i><i></i><i></i></span>`;
const cities = () => [...new Set(state.meta.units.map(u => u.city))].map(city => [city,city]);
const categories = () => state.meta.categories.map(c => [c.id,c.name]);
const units = () => state.meta.units.map(u => [u.id,u.name]);

async function api(path, data) {
    const response = await fetch(`/api${path}`, data === undefined ? {} : {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)
    });
    const result = await response.json();
    if (!response.ok) throw Object.assign(new Error(result.error || "请求失败"), {status:response.status});
    return result;
}

function toast(message) {
    const el = document.querySelector("#toast");
    el.textContent = message;
    el.classList.add("visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("visible"), 3400);
}

function formData(form) {
    return Object.fromEntries(new FormData(form));
}

function pager(result) {
    const pages = Math.max(1,Math.ceil(result.total/result.size));
    if (pages===1) return "";
    return `<nav class="pager" aria-label="分页"><button class="btn outline" data-page="${result.page-1}" ${result.page===1 ? "disabled" : ""}>上一页</button>
        <span>第 ${result.page} / ${pages} 页</span><button class="btn outline" data-page="${result.page+1}" ${result.page===pages ? "disabled" : ""}>下一页</button></nav>`;
}

function bindPager(root, change) {
    root.querySelectorAll("[data-page]").forEach(button => button.onclick = () => change(Number(button.dataset.page)));
}

function bindForm(root, handle) {
    const form = root.querySelector("form");
    if (!form) return;
    form.addEventListener("submit", async event => {
        event.preventDefault();
        const button = event.submitter || form.querySelector('button[type="submit"]');
        button.disabled = true;
        const error = form.querySelector(".form-error");
        if (error) error.textContent = "";
        try {
            await handle(formData(form), form, button);
        } catch (err) {
            if (error) error.textContent = err.message;
            else toast(err.message);
        } finally {
            button.disabled = false;
        }
    });
}

function modal(title, content, submit, handle) {
    if (dialog.open) dialog.close();
    dialog.innerHTML = `<div class="modal-title"><h2>${esc(title)}</h2><button class="icon-button" aria-label="关闭">×</button></div>
        ${handle ? `<form class="form">${content}<p class="form-error" role="alert"></p><div class="actions"><button type="submit" class="btn primary">${esc(submit)}</button></div></form>` : content}`;
    dialog.querySelector(".icon-button").onclick = () => dialog.close();
    if (handle) bindForm(dialog, handle);
    dialog.showModal();
}

const input = (key, title, value="", options={}) => `<label>${esc(title)}
    <input name="${key}" value="${esc(value)}" type="${options.type || "text"}" ${options.optional ? "" : "required"}
        ${options.max ? `maxlength="${options.max}"` : ""} ${options.minLength ? `minlength="${options.minLength}"` : ""}
        ${options.readonly ? "readonly" : ""} ${options.extra || ""}></label>`;
const area = (key, title, value="", max=800, optional=false) => `<label>${esc(title)}
    <textarea name="${key}" maxlength="${max}" rows="3" ${optional ? "" : "required"}>${esc(value)}</textarea></label>`;
const select = (key, title, items, value, placeholder) => `<label>${esc(title)}
    <select name="${key}" required>${opt(items,value,placeholder)}</select></label>`;

function routeNow() {
    return location.hash.slice(1) || "catalog";
}

function headerView() {
    const route = routeNow();
    const current = route.split("/")[0];
    const account = state.me?.account;
    const workspace = account?.role === "user" ? "my-bookings" : account?.role === "unit" ? "unit" : "admin";
    const linked = (id,label,active) => `<a href="#${id}" ${active ? 'class="active" aria-current="page"' : ""}>${label}</a>`;
    header.innerHTML = `<div class="wrap header-row">
        <a class="brand" href="#catalog">${heroIcon}<span><b>仪享</b><small>科研设备共享平台</small></span></a>
        <nav aria-label="主导航">${linked("catalog","仪器大厅",["catalog","equipment"].includes(current))}
          ${linked("announcements","平台动态",current==="announcements")}
          ${linked("assistant","AI 助手",current==="assistant")}
          ${account ? linked(workspace,account.role==="user" ? "我的预约" : "工作台",current===workspace) : ""}
          ${account ? linked("suggestions","建议反馈",current==="suggestions") : ""}</nav>
        <div class="identity">${account ? `<span class="user-label"><small>${labels[account.role]}</small><b>${esc(account.name)}</b></span>
          <button class="btn outline" id="logout">退出</button>` : `<button class="btn primary" id="login">登录平台 <span aria-hidden="true">↗</span></button>`}</div>
      </div>`;
    header.querySelector("#login")?.addEventListener("click", () => login());
    header.querySelector("#logout")?.addEventListener("click", async () => {
        try {
            await api("/logout", {});
            state.me.account = null;
            state.bookingDraft = null;
            if (routeNow() === "catalog") render();
            else location.hash = "catalog";
            toast("已退出登录");
        } catch (err) {
            toast(err.message);
        }
    });
}

function login(returnTo) {
    const demo = state.me.demo ? `<fieldset class="sample-logins">
        <legend>演示账号一键登录</legend>
        <div class="sample-login-row"><span>普通用户与主管部门</span>
            <button type="button" data-demo="researcher">普通用户</button>
            <button type="button" data-demo="admin">主管部门</button>
        </div>
        <div class="sample-login-row"><span>管理单位</span>
            <button type="button" data-demo="lab">北辰大学</button>
            <button type="button" data-demo="lab2">海河科研院</button>
            <button type="button" data-demo="lab3">启明研究所</button>
        </div></fieldset>` : "";
    modal("登录平台", input("username","账号","",{max:40,extra:'autocomplete="username"'}) +
        input("password","密码","",{type:"password",max:128,extra:'autocomplete="current-password"'}) + demo +
        '<p class="muted">首次使用？ <button class="link-button" type="button" id="register">注册普通用户</button></p>',
        "登录", async values => {
            state.me.account = await api("/login", values);
            dialog.close();
            toast(`已登录 · ${state.me.account.name}`);
            const destination = returnTo || (state.me.account.role === "admin" ? "admin" : state.me.account.role === "unit" ? "unit" : routeNow());
            if (destination === routeNow()) render();
            else location.hash = destination;
        });
    dialog.querySelectorAll("[data-demo]").forEach(button => button.onclick = () => {
        const form = button.form;
        const submit = form.querySelector('button[type="submit"]');
        if (submit.disabled) return;
        form.elements.username.value = button.dataset.demo;
        form.elements.password.value = "Demo2026!";
        form.requestSubmit(submit);
    });
    dialog.querySelector("#register").onclick = () => modal("注册普通用户",
        input("name","显示名称","",{max:80}) + input("username","账号","",{max:40,minLength:3}) +
        input("password","密码","",{type:"password",max:128,minLength:8,extra:'autocomplete="new-password"'}),
        "注册", async values => {
            await api("/register",values);
            login(returnTo);
            toast("注册成功，请登录");
        });
}

function card(e) {
    const image = photos[e.icon] || "laboratory";
    return `<article class="equipment-card">
        <a class="equip-photo photo-${esc(e.icon)}" href="#equipment/${e.equipment_id}" aria-label="${esc(e.name)}">
          <img src="/images/${image}.jpg" alt="" loading="lazy"><span>${esc(e.category)}</span>
        </a>
        <div class="equip-body"><p class="model">${esc(e.model)}</p>
          <h3><a href="#equipment/${e.equipment_id}">${esc(e.name)}</a></h3>
          <p class="description">${esc(e.description)}</p>
          <p class="position"><span aria-hidden="true">⌖</span> ${esc(e.city)} · ${esc(e.unit)}</p>
          <div class="equip-bottom"><span>${e.review_count ? `<b class="rating">★ ${esc(e.rating)}</b> <span class="muted">(${e.review_count})</span>` : `<span class="muted">暂无评价</span>`}</span>
            <a class="inline-link" href="#equipment/${e.equipment_id}">查看设备 <span aria-hidden="true">→</span></a></div>
        </div>
      </article>`;
}

function catalogView(ticket) {
    const {summary,categories: types} = state.meta;
    const chosen = state.filter;
    main.innerHTML = `<section class="hero">
      <div class="wrap hero-inner"><div class="hero-copy">
        <p class="eyebrow"><span></span> 科研仪器开放共享</p>
        <h1>查找并预约科研设备</h1>
        <p class="hero-text">按实验需求查找仪器，查看开放时段并提交使用申请。</p>
        <form id="search" class="searchbar" role="search">
          <label class="sr-only" for="keyword">设备搜索</label><span class="magnify" aria-hidden="true"></span>
          <input id="keyword" name="q" value="${esc(chosen.q)}" maxlength="100" placeholder="输入设备名称、型号、编号或关键词">
          <button type="submit" class="btn primary">搜索设备</button>
        </form>
        <div class="hero-stats"><div><b>${summary.devices}</b><span>共享设备</span></div>
          <div><b>${summary.units}</b><span>入驻单位</span></div><div><b>${summary.cities}</b><span>覆盖城市</span></div></div>
      </div></div></section>
      <section class="wrap catalog" aria-label="设备目录">
        <div class="section-title"><div><h2>按类别查找</h2></div>
          <button class="btn outline" id="advanced" aria-expanded="${Boolean(chosen.city || chosen.unit || chosen.date)}"><span aria-hidden="true">☷</span> 高级筛选</button></div>
        <div class="categories"><button type="button" data-category="" aria-pressed="${!chosen.category}" class="category ${!chosen.category ? "category-active" : ""}"><b aria-hidden="true">▦</b>全部设备</button>
          ${types.map(c => `<button type="button" data-category="${c.id}" aria-pressed="${String(c.id)===chosen.category}" class="category ${String(c.id)===chosen.category ? "category-active" : ""}"><b aria-hidden="true">${icons[c.icon]}</b>${esc(c.name)}</button>`).join("")}
        </div>
        <form class="filters" id="filters" ${chosen.city || chosen.unit || chosen.date ? "" : "hidden"}>
          <label>所在城市<select name="city">${opt(cities(),chosen.city,"所有城市")}</select></label>
          <label>管理单位<select name="unit">${opt(units(),chosen.unit,"所有单位")}</select></label>
          <label>可预约日期<input type="date" name="date" min="${dateAfter(state.me.now,0)}" max="${dateAfter(state.me.now,90)}" value="${esc(chosen.date)}"></label>
          <button type="submit" class="btn primary">应用筛选</button>
          <button type="button" class="btn outline" id="reset">清除筛选</button>
        </form>
        <div class="section-title results-heading" id="results-heading"><h2>${chosen.category ? esc(types.find(c => String(c.id)===chosen.category)?.name || "设备目录") : "设备目录"}</h2><span id="result-count" class="muted"></span></div>
        <div id="results" aria-live="polite">${empty("正在查询设备…")}</div>
      </section>`;
    const results = main.querySelector("#results");
    const search = main.querySelector("#search");
    const filters = main.querySelector("#filters");
    const refresh = (scroll=false) => {
        state.catalogPage = 1;
        catalogView(ticket);
        if (scroll) main.querySelector("#results-heading").scrollIntoView({behavior:"smooth"});
    };
    search.onsubmit = event => {
        event.preventDefault();
        chosen.q = formData(search).q.trim();
        refresh(true);
    };
    main.querySelectorAll("[data-category]").forEach(button => button.onclick = () => {
        chosen.category = button.dataset.category;
        refresh();
    });
    main.querySelector("#advanced").onclick = event => {
        filters.hidden = !filters.hidden;
        event.currentTarget.setAttribute("aria-expanded",String(!filters.hidden));
    };
    filters.onsubmit = event => {
        event.preventDefault();
        Object.assign(chosen,formData(filters));
        refresh();
    };
    main.querySelector("#reset").onclick = () => {
        state.filter = {};
        refresh();
    };
    api(`/equipment?${qs({...chosen,page:state.catalogPage})}`).then(result => {
        if (ticket !== state.generation || !results.isConnected) return;
        state.catalogPage = result.page;
        main.querySelector("#result-count").textContent = `共 ${result.total} 台设备`;
        results.innerHTML = result.items.length ? `<div class="equipment-grid">${result.items.map(card).join("")}</div>${pager(result)}` :
            empty("没有符合条件的设备","可以调整关键词、类别或高级筛选条件。");
        bindPager(results,page => {
            state.catalogPage = page;
            catalogView(ticket);
            main.querySelector("#results-heading").scrollIntoView();
        });
    }).catch(error => results.innerHTML = empty("设备查询失败",error.message));
}


function page(title, subtitle, content, nav = "") {
    main.innerHTML = `<section class="wrap page"><div class="page-head"><div><h1>${esc(title)}</h1>
      ${subtitle ? `<p>${esc(subtitle)}</p>` : ""}</div></div>${nav}${content}</section>`;
}

async function equipmentView(id, day, ticket) {
    const e = await api(`/equipment/${id}${day ? `?date=${encodeURIComponent(day)}` : ""}`);
    if (ticket !== state.generation) return;
    const average = e.reviews.length ? (e.reviews.reduce((total,r) => total + r.rating,0) / e.reviews.length).toFixed(1) : null;
    const link = `https://www.openstreetmap.org/?mlat=${e.latitude}&mlon=${e.longitude}#map=17/${e.latitude}/${e.longitude}`;
    const image = photos[e.icon] || "laboratory";
    const now = dateAfter(state.me.now,0);
    const first = e.schedule[0]?.date || now;
    const next = dateAfter(first,7);
    const prev = dateAfter(first,-7);
    main.innerHTML = `<section class="wrap page">
      <a href="#catalog" class="back">← 返回仪器大厅</a>
      <section class="detail-top panel"><img class="detail-image" src="/images/${image}.jpg" alt="">
        <div><div>${status("published",e.category)} <span class="model">${esc(e.code)}</span></div><h1>${esc(e.name)}</h1>
        <p class="model">${esc(e.model)}</p><p>${esc(e.description)}</p>
        <div class="detail-meta"><span>${esc(e.unit)} / ${esc(e.lab)}</span>
        <span>已完成 ${e.completed} 单${average ? ` · ★ ${average}（${e.reviews.length} 条评价）` : ""}</span></div></div>
      </section>
      <div class="detail-grid"><div>
        <section class="panel section-panel"><h2>共享时间与预约</h2>
          <p class="muted">北京时间 · ${weekdays.filter((_,i) => e.weekdays & (1<<i)).join("、")} ${esc(e.opens)}–${esc(e.closes)}</p>
          <div class="calendar-controls"><button class="btn outline" id="prev" ${first<=now ? "disabled" : ""}>上一周</button>
            <label class="calendar-date">起始日期<input id="schedule-date" type="date" min="${now}" max="${dateAfter(now,90)}" value="${first}"></label>
            <button class="btn outline" id="next" ${next>dateAfter(now,90) ? "disabled" : ""}>下一周</button>
          </div>
          <div class="calendar">${e.schedule.map(d => `<div class="day">
            <div><b>${d.date.slice(5)}</b><small>${weekdays[d.weekday]}</small></div><div class="time-blocks">
            ${d.free.map(r => `<button class="slot" data-slot="${d.date}|${r.start}|${r.end}">${r.start}–${r.end} <span>可预约</span></button>`).join("")}
            ${d.reserved.map(r => `<span class="slot occupied">${esc(r.starts.slice(11))}–${esc(r.ends.slice(11))} 已占用</span>`).join("")}
            ${d.maintenance.map(r => `<span class="slot occupied" title="${esc(r.reason)}">${esc(r.starts.slice(11))}–${esc(r.ends.slice(11))} 维护</span>`).join("")}
            ${!d.free.length && !d.reserved.length && !d.maintenance.length ? '<span class="muted">无可用时段</span>' : ""}</div></div>`).join("")}</div>
        </section>
        <section class="panel section-panel"><h2>服务评价</h2>${e.reviews.length ? e.reviews.map(r => `
          <article class="review"><span class="rating" aria-label="${r.rating} 星">${"★".repeat(r.rating)}${"☆".repeat(5-r.rating)}</span>
          <time>${showDate(r.at)}</time><p>${esc(r.comment)}</p></article>`).join("") : empty("暂无服务评价")}</section>
      </div><aside>
        <section class="panel section-panel"><h2>地理位置</h2><div class="map-graphic" aria-hidden="true"><span>⌖</span></div>
          <p>${esc(e.address)}</p><small class="muted">纬度 ${e.latitude} · 经度 ${e.longitude}</small>
          <p><a class="inline-link" href="${esc(link)}" target="_blank" rel="noopener noreferrer">在地图中查看 ↗</a></p>
        </section>
        <section class="panel section-panel"><h2>服务须知</h2><p>${esc(e.service)}</p><p class="muted">联系咨询 · ${esc(e.contact)}</p></section>
      </aside></div></section>`;
    function changeDay(date) {
        location.hash = `equipment/${id}/${date}`;
    }
    main.querySelector("#prev").onclick = () => changeDay(prev < now ? now : prev);
    main.querySelector("#next").onclick = () => changeDay(next);
    main.querySelector("#schedule-date").onchange = event => {
        if (event.target.value && event.target.validity.valid) changeDay(event.target.value);
    };
    main.querySelectorAll("[data-slot]").forEach(button => button.onclick = () => {
        const current = state.me.account;
        if (!current) return login(routeNow());
        if (current.role !== "user") return toast("请使用普通用户账号预约");
        const [date,start,end] = button.dataset.slot.split("|");
        const draft = state.bookingDraft?.id === id ? state.bookingDraft.purpose : "";
        const hourEnd = start => new Date(new Date(`${date}T${start}:00Z`).getTime()+3600000).toISOString().slice(0,16);
        modal("预约设备", `<p class="muted">${esc(e.name)} · ${date} · ${start}–${end}（北京时间）</p>` +
            select("duration","预约时长",[["hour","1 小时（以空闲时段为限）"],["custom","自定义"]],"hour") + '<div class="form-grid">' +
            input("start","开始时间",start,{type:"time",extra:`min="${start}" max="${end}"`}) +
            input("end","结束时间",end,{type:"time",extra:`min="${start}" max="${end}"`}) + '</div><output id="booking-preview" aria-live="polite"></output>' +
            area("purpose","实验与使用目的",draft,600), "提交预约", async values => {
                if (values.start >= values.end) throw new Error("结束时间须晚于开始时间");
                try {
                    await api(`/equipment/${id}/book`, {starts:`${date}T${values.start}`,ends:`${date}T${values.end}`,purpose:values.purpose});
                } catch (error) {
                    if (error.status !== 409) throw error;
                    state.bookingDraft = {id,purpose:values.purpose};
                    dialog.close();
                    await render();
                    toast(`${error.message}。已保留使用目的`);
                    return;
                }
                state.bookingDraft = null;
                dialog.close();
                toast("已提交预约，等待管理单位审核");
                location.hash = "my-bookings";
            });
        const {duration,start:startField,end:endField} = dialog.querySelector("form").elements;
        const updatePreview = () => {
            endField.readOnly = duration.value === "hour";
            if (endField.readOnly && startField.value) endField.value = [hourEnd(startField.value),`${date}T${end}`].sort()[0].slice(11);
            dialog.querySelector("#booking-preview").textContent = `实际预约 ${date} ${startField.value}–${endField.value}（北京时间）`;
        };
        [duration,startField,endField].forEach(field => field.addEventListener("input",updatePreview));
        updatePreview();
    });
}

const unitTabs = [["unit","预约审核"],["unit/equipment","仪器填报"],["unit/maintenance","停用维护"],["unit/labs","实验室管理"]];
const adminTabs = [["admin","数据统计"],["admin/audit","仪器审核"],["admin/accounts","用户管理"],
                   ["admin/units","单位管理"],["admin/news","动态发布"],["suggestions","建议处理"]];

function confirmAction(title, copy, submit, action) {
    modal(title, `<p>${esc(copy)}</p>`, submit, async () => {
        await action();
        dialog.close();
        await render();
    });
}

async function bookingsView(isUnit, ticket) {
    const selected = state.selection?.route === routeNow() ? state.selection.value : "";
    const result = await api(`/bookings?${qs({status:selected,page:state.bookingPage})}`);
    if (ticket !== state.generation) return;
    state.bookingPage = result.page;
    const rows = result.items;
    const filter = `<div class="toolbar"><label>订单状态 <select id="booking-filter">
      ${opt(["pending","approved","rejected","completed","cancelled","expired"].map(s => [s,labels[s]]),selected,"全部状态")}
      </select></label><span class="muted">共 ${result.total} 笔预约</span></div>`;
    const items = rows.map(row => {
        const pending = row.status==="pending";
        const approved = row.status==="approved";
        const completed = row.status==="completed";
        const buttons = isUnit ? (
            pending ? `${row.starts>state.me.now ? '<button data-action="approve" class="btn primary">通过</button>' : ""}
              <button data-action="reject" class="btn outline">拒绝</button>` :
            approved && row.ends<=state.me.now ? '<button data-action="complete" class="btn primary">确认服务完成</button>' : ""
        ) : (
            pending || (approved && row.starts>state.me.now) ? '<button data-action="cancel" class="btn outline">取消预约</button>' :
            completed && !row.rating ? '<button data-action="review" class="btn primary">评价服务</button>' : ""
        );
        return `<article class="record panel" data-booking="${row.id}">
          <div class="record-head"><div><span class="model">预约 #${row.id}</span>
            <h3><a href="#equipment/${row.equipment_id}">${esc(row.equipment)}</a></h3></div>${status(row.status)}</div>
          <dl class="record-meta"><div><dt>使用时间</dt><dd>${showDate(row.starts)}–${esc(row.ends.slice(11))}</dd></div>
            <div><dt>${isUnit ? "申请人" : "实验室"}</dt><dd>${esc(isUnit ? row.applicant : row.lab)}</dd></div></dl>
          <p class="preserve">${esc(row.purpose)}</p>
          ${row.reason ? `<p class="note">${row.status === "rejected" ? "拒绝理由" : "状态说明"} · ${esc(row.reason)}</p>` : ""}
          ${row.rating ? `<p class="note"><span class="rating">${"★".repeat(row.rating)}</span> ${esc(row.comment)}</p>` : ""}
          <div class="record-footer"><details data-history="${row.id}"><summary>处理记录</summary><div aria-live="polite"></div></details>
            <div class="actions">${buttons}</div></div></article>`;
    }).join("");
    page(isUnit ? "管理单位工作台" : "我的预约", isUnit ? "审核本单位设备的使用申请，服务结束后确认完成。" : "查看预约进度、取消预约或评价已完成的服务。",
         filter + (items || empty("暂无预约记录")) + pager(result), isUnit ? tabs(unitTabs,"unit") : "");
    bindPager(main,page => { state.bookingPage = page; render(); window.scrollTo(0,0); });
    main.querySelectorAll("[data-history]").forEach(details => details.ontoggle = async () => {
        if (!details.open || details.dataset.loaded) return;
        const output = details.querySelector("div");
        details.dataset.loaded = "true";
        output.textContent = "正在加载…";
        try {
            const events = await api(`/bookings/${details.dataset.history}/events`);
            output.innerHTML = `<ol>${events.map(event => `<li>${showDate(event.at)} · ${esc(event.actor)} · ${esc(labels[event.status])}${event.note ? ` · ${esc(event.note)}` : ""}</li>`).join("")}</ol>`;
        } catch (error) {
            delete details.dataset.loaded;
            output.textContent = `${error.message}。请展开重试。`;
        }
    });
    main.querySelector("#booking-filter").onchange = event => {
        state.bookingPage = 1;
        state.selection = {route:routeNow(),value:event.target.value};
        render();
    };
    main.querySelectorAll("[data-action]").forEach(button => button.onclick = () => {
        const id = button.closest("[data-booking]").dataset.booking;
        const action = button.dataset.action;
        const path = `/bookings/${id}/status`;
        if (action === "reject") {
            modal("拒绝预约",area("reason","拒绝理由","",500),"确认拒绝",async values => {
                await api(path,{action,...values});
                dialog.close(); toast("已拒绝预约"); render();
            });
        } else if (action === "review") {
            modal("评价服务",select("rating","评分",[[5,"5 星 · 非常满意"],[4,"4 星 · 满意"],[3,"3 星 · 一般"],[2,"2 星 · 不满意"],[1,"1 星 · 很不满意"]],5) +
                area("comment","服务评价"),"提交评价",async values => {
                await api(`/bookings/${id}/review`,values);
                dialog.close(); toast("评价已提交"); render();
            });
        } else {
            const titles = {approve:"通过预约",cancel:"取消预约",complete:"确认服务完成"};
            const descriptions = {approve:"通过后将锁定该仪器的预约时段。",cancel:"取消后将释放已确认的预约时段。",complete:"确认后，申请人可以评价本次仪器服务。"};
            confirmAction(titles[action],descriptions[action],"确认",async () => {
                await api(path,{action}); toast("订单状态已更新");
            });
        }
    });
}


async function submissionsView(isAdmin, ticket) {
    const [all,labs] = await Promise.all([api("/submissions"), isAdmin ? Promise.resolve([]) : api("/labs")]);
    if (ticket !== state.generation) return;
    const active = state.selection?.route === routeNow() ? state.selection.value : (isAdmin ? "pending" : "");
    const rows = all.filter(item => !active || item.status===active);
    const latest = new Map();
    all.forEach(item => {
        if (!latest.has(item.equipment_id)) latest.set(item.equipment_id,item.id);
    });
    const items = rows.map(item => `<article class="record panel" data-submission="${item.id}">
      <div class="record-head"><div><span class="model">${esc(item.code)} · ${esc(item.category)}</span><h3>${esc(item.name)}</h3></div>
        ${status(item.status,item.status==="rejected" ? "已退回" : "")}</div>
      <dl class="record-meta"><div><dt>管理单位 / 实验室</dt><dd>${esc(item.unit)} / ${esc(item.lab)}</dd></div>
        <div><dt>填报时间</dt><dd>${showDate(item.submitted_at)}</dd></div></dl>
      ${item.reason ? `<p class="note">审核意见 · ${esc(item.reason)}</p>` : ""}
      <div class="record-footer"><details><summary>填报详情</summary>
        <dl class="definition"><dt>规格型号</dt><dd>${esc(item.model)}</dd><dt>地点</dt><dd>${esc(item.address)}（${item.latitude}, ${item.longitude}）</dd>
        <dt>开放安排</dt><dd>${weekdays.filter((_,i) => item.weekdays & (1<<i)).join("、")} ${esc(item.opens)}–${esc(item.closes)}</dd>
        <dt>基本介绍</dt><dd>${esc(item.description)}</dd><dt>服务说明</dt><dd>${esc(item.service)}</dd><dt>联系方式</dt><dd>${esc(item.contact)}</dd>
        <dt>填报人</dt><dd>${esc(item.submitted_name)}</dd>${item.reviewer_name ?
            `<dt>审核记录</dt><dd>${esc(item.reviewer_name)} · ${showDate(item.reviewed_at)}</dd>` : ""}</dl>
        </details><div class="actions">${isAdmin && item.status==="pending" ?
            '<button data-decision="rejected" class="btn outline">退回</button><button data-decision="published" class="btn primary">通过并发布</button>' :
            !isAdmin && item.id===latest.get(item.equipment_id) && item.status!=="pending" ?
                '<button data-edit class="btn outline">更新填报</button>' : ""}</div></div></article>`).join("");
    page(isAdmin ? "仪器信息审核" : "仪器信息填报",
         isAdmin ? "核对管理单位上报的设备信息，审核通过后在仪器大厅发布。" : "提交本单位实验室的设备信息与共享安排，供主管部门审核。",
         `<div class="toolbar"><label>审核状态 <select id="audit-filter">${opt(
             [["pending","待审核"],["published","已发布"],["rejected","已退回"],["superseded","已更新"]],active,"全部状态"
         )}</select></label><span class="muted">共 ${rows.length} 条</span>
         ${isAdmin ? "" : '<button class="btn primary push" id="new-submission">填报仪器</button>'}</div>` +
         (items || empty("暂无此状态的填报")), tabs(isAdmin ? adminTabs : unitTabs,isAdmin ? "admin/audit" : "unit/equipment"));
    main.querySelector("#audit-filter").onchange = event => {
        state.selection = {route:routeNow(),value:event.target.value};
        render();
    };
    main.querySelector("#new-submission")?.addEventListener("click", () => {
        if (!labs.length) {
            toast("请先在实验室管理中新增本单位实验室");
            location.hash = "unit/labs";
        } else {
            submissionForm(labs);
        }
    });
    main.querySelectorAll("[data-edit]").forEach(button => button.onclick = () => {
        const row = rows.find(item => item.id === Number(button.closest("[data-submission]").dataset.submission));
        submissionForm(labs,row);
    });
    main.querySelectorAll("[data-decision]").forEach(button => button.onclick = () => {
        const id = button.closest("[data-submission]").dataset.submission;
        const decision = button.dataset.decision;
        const publish = decision==="published";
        modal(publish ? "审核并发布" : "退回仪器填报",
            area("reason",publish ? "审核意见（选填）" : "退回理由","",500,publish),
            publish ? "确认发布" : "确认退回", async values => {
                await api(`/submissions/${id}/decision`,{decision,...values});
                dialog.close(); toast(publish ? "仪器已公开发布" : "已退回填报"); render();
            });
    });
}

function submissionForm(labs, item = {}) {
    const editing = Boolean(item.id);
    const time = {type:"time"};
    modal(editing ? "更新仪器填报" : "填报仪器信息",`<div class="form-grid">
        ${input("code","仪器编号",item.code,{max:40,readonly:editing})}
        ${select("lab_id","实验室",labs.filter(l => !editing || l.id===item.lab_id).map(l => [l.id,l.name]),item.lab_id,"选择实验室")}
        ${input("name","仪器名称",item.name,{max:120})}
        ${select("category_id","设备类别",categories(),item.category_id,"选择类别")}
        ${input("model","规格型号",item.model,{max:100})}
        ${input("contact","联系方式",item.contact,{max:120})}
      </div>${input("address","详细地址",item.address,{max:200})}<div class="form-grid">
        ${input("latitude","纬度（十进制）",item.latitude,{type:"number",extra:'step="any" min="-90" max="90"'})}
        ${input("longitude","经度（十进制）",item.longitude,{type:"number",extra:'step="any" min="-180" max="180"'})}
      </div>
      <fieldset><legend>每周开放日</legend><div class="checks">${weekdays.map((day,i) => `
        <label><input type="checkbox" name="day" value="${1<<i}" ${(item.weekdays ?? 31)&(1<<i) ? "checked" : ""}>${day}</label>`).join("")}</div></fieldset>
      <div class="form-grid">${input("opens","每日开始（北京时间）",item.opens || "09:00",time)}
        ${input("closes","每日结束（北京时间）",item.closes || "17:00",time)}</div>
      ${area("description","设备介绍",item.description,1500)}${area("service","服务内容与要求",item.service,1000)}`,
      "提交审核",async (values,form) => {
          values.weekdays = new FormData(form).getAll("day").reduce((total,value) => total + Number(value),0);
          if (!values.weekdays) throw new Error("请至少选择一个开放日");
          if (editing) values.equipment_id = item.equipment_id;
          await api("/submissions",values);
          dialog.close(); toast("仪器信息已提交审核"); render();
      });
}

async function unitsOrLabsView(isAdmin,ticket) {
    const rows = isAdmin ? state.meta.units : await api("/labs");
    if (ticket !== state.generation) return;
    const name = isAdmin ? "管理单位" : "实验室";
    page(isAdmin ? "管理单位名录" : "本单位实验室", isAdmin ? "维护账号与设备归属所用的单位名录。" : "添加实验室后即可为其填报共享仪器。",
        `<div class="toolbar"><span class="muted">共 ${rows.length} 个${name}</span>
         <button id="add-group" class="btn primary push">新增${name}</button></div>` +
         (rows.length ? `<div class="panel table-scroll"><table><thead><tr><th>名称</th>${isAdmin ? "<th>所在城市</th>" : ""}</tr></thead>
           <tbody>${rows.map(row => `<tr><td>${esc(row.name)}</td>${isAdmin ? `<td>${esc(row.city)}</td>` : ""}</tr>`).join("")}</tbody></table></div>` :
          empty(`暂无${name}`)), tabs(isAdmin ? adminTabs : unitTabs,isAdmin ? "admin/units" : "unit/labs"));
    main.querySelector("#add-group").onclick = () => modal(`新增${name}`,input("name",`${name}名称`,"",{max:120}) +
        (isAdmin ? input("city","所在城市","",{max:60}) : ""), "保存",async values => {
            await api(isAdmin ? "/units" : "/labs",values);
            dialog.close(); toast(`已新增${name}`); render();
        });
}

async function accountsView(ticket) {
    const selected = state.selection?.route === routeNow() ? state.selection.value : "";
    const rows = await api(`/accounts?${qs({role:selected})}`);
    if (ticket !== state.generation) return;
    page("用户管理","管理普通用户和管理单位账号，包括启停账号与重置密码。",
        `<div class="toolbar"><label>用户角色 <select id="accounts-filter">${opt([["user","普通用户"],["unit","管理单位"]],selected,"全部角色")}</select></label>
         <span class="muted">共 ${rows.length} 个账号</span><button id="add-account" class="btn primary push">新增账号</button></div>` +
        (rows.length ? `<div class="panel table-scroll"><table><thead><tr><th>姓名 / 账号</th><th>角色</th><th>所属单位</th><th>状态</th><th>操作</th></tr></thead>
          <tbody>${rows.map(row => `<tr><td><b>${esc(row.name)}</b><small class="table-note">${esc(row.username)}</small></td>
            <td>${labels[row.role]}</td><td>${esc(row.unit || "—")}</td><td>${row.active ? status("published","启用") : status("cancelled","停用")}</td>
            <td><button class="btn outline" data-account="${row.id}">编辑</button></td></tr>`).join("")}</tbody></table></div>` : empty("暂无账号")),
        tabs(adminTabs,"admin/accounts"));
    main.querySelector("#accounts-filter").onchange = event => {
        state.selection = {route:routeNow(),value:event.target.value};
        render();
    };
    main.querySelector("#add-account").onclick = () => {
        modal("新增用户账号",input("name","显示名称","",{max:80}) + input("username","账号","",{max:40,minLength:3}) +
            input("password","初始密码","",{type:"password",max:128,minLength:8,extra:'autocomplete="new-password"'}) +
            select("role","用户角色",[["user","普通用户"],["unit","管理单位"]],"user") +
            `<div id="account-unit" hidden>${select("unit_id","所属单位",units(),"","选择单位")}</div>`,"创建",async values => {
                await api("/accounts",values); dialog.close(); toast("账号已创建"); render();
            });
        const field = dialog.querySelector("#account-unit");
        const roleSelect = dialog.querySelector("[name=role]");
        const toggle = () => {
            field.hidden = roleSelect.value !== "unit";
            field.querySelector("select").disabled = field.hidden;
        };
        roleSelect.onchange = toggle;
        toggle();
    };
    main.querySelectorAll("[data-account]").forEach(button => button.onclick = () => {
        const row = rows.find(item => item.id===Number(button.dataset.account));
        modal(`编辑账号 · ${row.username}`,input("name","显示名称",row.name,{max:80}) +
            select("active","账号状态",[[1,"启用"],[0,"停用"]],row.active) +
            input("password","重置密码（选填）","",{type:"password",max:128,minLength:8,optional:true,extra:'autocomplete="new-password"'}),
            "保存",async values => {
                await api(`/accounts/${row.id}/update`,values);
                dialog.close(); toast("账号已更新"); render();
            });
    });
}

async function maintenanceView(ticket) {
    const versions = await api("/submissions?status=published");
    if (ticket !== state.generation) return;
    const current = versions.find(item => item.equipment_id === state.maintenanceDevice) || versions[0];
    const records = current ? await api(`/equipment/${current.equipment_id}/maintenance`) : [];
    if (ticket !== state.generation) return;
    page("设备停用维护","维护期间暂停设备预约。已有预约受影响时，确认后会取消订单并记录原因。",
      current ? `<div class="toolbar"><label>选择设备 <select id="maintenance-device">${opt(versions.map(v=>[v.equipment_id,`${v.name} · ${v.code}`]),current.equipment_id)}</select></label>
      <button class="btn primary push" id="add-maintenance">安排维护</button></div>` + (records.map(row => `<article class="panel record">
        <div class="record-head"><h3>${showDate(row.starts)} 至 ${showDate(row.ends)}</h3>${status(row.cancelled_at ? "cancelled" : row.ends<=state.me.now ? "completed" : "pending",row.cancelled_at ? "已取消" : row.ends<=state.me.now ? "已结束" : row.starts<=state.me.now ? "维护中" : "待开始")}</div>
        <p>${esc(row.reason)}</p>${!row.cancelled_at && row.ends>state.me.now ? `<button class="btn outline" data-cancel-window="${row.id}">解除维护</button>` : ""}</article>`).join("") || empty("暂无维护记录")) : empty("暂无已发布设备"),tabs(unitTabs,"unit/maintenance"));
    if (!current) return;
    const path = `/equipment/${current.equipment_id}/maintenance`;
    main.querySelector("#maintenance-device").onchange = event => { state.maintenanceDevice = Number(event.target.value); render(); };
    main.querySelector("#add-maintenance").onclick = () => {
        const submit = async values => {
            const result = await api(path,values);
            if (result.affected) {
                modal("确认受影响预约",`<p>确认后将取消以下 ${result.affected.length} 笔预约，并向申请人显示维护原因。</p><ul>${result.affected.map(row => `<li>#${row.id} · ${esc(row.applicant)} · ${showDate(row.starts)}–${esc(row.ends.slice(11))}</li>`).join("")}</ul>`,"确认维护并取消预约",() => submit({...values,confirmed_ids:result.affected.map(row => row.id)}));
                return;
            }
            dialog.close(); toast("已安排维护"); render();
        };
        modal("安排设备维护",input("starts","开始时间（北京时间）",state.me.now,{type:"datetime-local"}) +
          input("ends","结束时间（北京时间）","",{type:"datetime-local"}) + area("reason","维护原因","",460),"保存维护安排",submit);
    };
    main.querySelectorAll("[data-cancel-window]").forEach(button => button.onclick = () => confirmAction("解除维护","解除后会重新开放剩余时段，已取消的预约可由申请人重新提交。","解除维护",async () => {
        await api(`/maintenance/${button.dataset.cancelWindow}/cancel`,{}); toast("已解除维护");
    }));
}

async function statsView(ticket) {
    const stats = await api(`/stats?${qs(state.utilization)}`);
    if (ticket !== state.generation) return;
    const summary = [["已发布设备",stats.summary.published],["待审填报",stats.summary.pending],
        ["管理单位",stats.summary.units],["预约总量",stats.summary.bookings],["启用的普通用户",stats.summary.users],
        ["服务平均分",stats.summary.rating ?? "—"]];
    const chart = (name,rows) => `<section class="panel section-panel chart"><h2>${name}</h2>${rows.length ?
        rows.map(row => `<div class="bar-row"><div><span>${esc(labels[row.name] || row.name)}</span><b>${row.total}</b></div>
           <div class="bar"><span style="width:${row.total / Math.max(1,...rows.map(r=>r.total))*100}%"></span></div></div>`).join("") :
        empty("暂无统计数据")}</section>`;
    const usage = stats.utilization;
    page("主管部门工作台","查看设备共享分布、仪器填报和预约服务统计。",
        `<div class="metrics">${summary.map(([label,total]) => `<div class="panel metric"><span>${label}</span><b>${esc(total)}</b></div>`).join("")}</div>
        <section class="panel section-panel"><h2>设备利用率</h2><form id="utilization-filter" class="filters">
        ${input("from","开始日期",usage.from,{type:"date",extra:`max="${state.me.now.slice(0,10)}"`})}${input("to","结束日期",usage.to,{type:"date",extra:`max="${state.me.now.slice(0,10)}"`})}
        <label>管理单位<select name="unit">${opt(units(),state.utilization.unit,"全部单位")}</select></label>
        <label>类别<select name="category">${opt(categories(),state.utilization.category,"全部类别")}</select></label>
        <button class="btn primary" type="submit">查询利用率</button><p class="form-error" role="alert"></p></form>
        <div class="usage-metrics"><div><small>已完成使用小时数</small><b>${usage.completed_hours}</b></div><div><small>开放小时数</small><b>${usage.open_hours}</b></div><div><small>设备利用率</small><b>${usage.percent===null ? "—" : `${usage.percent}%`}</b></div></div>
        <p class="muted">按北京时间统计。开放时长扣除维护时段，使用时长按已完成预约计算。</p></section>
        <div class="charts">${chart("设备类别分布",stats.categories)}${chart("城市设备分布",stats.cities)}
        ${chart("单位设备分布",stats.units)}${chart("预约状态",stats.bookings)}</div>`,tabs(adminTabs,"admin"));
    bindForm(main,values => {
        if (values.from > values.to || (Date.parse(values.to)-Date.parse(values.from))/86400000 >= 366) throw new Error("请选择长度不超过 366 天的有效日期范围");
        state.utilization = values;
        return render();
    });
}

async function announcementsView(isAdmin,ticket) {
    const rows = await api("/announcements");
    if (ticket !== state.generation) return;
    page(isAdmin ? "动态发布" : "平台动态",isAdmin ? "发布本平台通知，或向平台用户转达国家平台动态。" : "",
        (isAdmin ? '<div class="toolbar"><button class="btn primary push" id="publish">发布动态</button></div>' : "") +
        (rows.length ? rows.map(row => `<article class="panel record"><div class="record-head"><div><small class="muted">${showDate(row.created_at)}</small>
            <h3>${esc(row.title)}</h3></div>${status(row.source,labels[row.source])}</div><p class="preserve">${esc(row.body)}</p></article>`).join("") :
         empty("暂无平台动态")),isAdmin ? tabs(adminTabs,"admin/news") : "");
    main.querySelector("#publish")?.addEventListener("click",() => modal("发布平台动态",
        input("title","标题","",{max:120}) + select("source","来源",[["local","本平台"],["national","国家平台"]],"local") +
        area("body","正文","",5000),"发布",async values => {
            await api("/announcements",values); dialog.close(); toast("动态已发布"); render();
        }));
}

async function suggestionsView(ticket) {
    const rows = await api("/suggestions");
    if (ticket !== state.generation) return;
    const admin = state.me.account.role==="admin";
    page(admin ? "建议处理" : "建议反馈",admin ? "回复用户建议，导出面向国家平台的建议并登记转报结果。" : "向本平台或国家平台提交改进建议，并查看处理进度。",
      (admin ? "" : '<div class="toolbar"><button id="suggest" class="btn primary push">提交建议</button></div>') +
      (rows.length ? rows.map(item => `<article class="panel record" data-suggestion="${item.id}">
        <div class="record-head"><div><small class="muted">${showDate(item.created_at)}${admin ? ` · ${esc(item.author)}` : ""}</small>
          <h3>${esc(item.subject)}</h3></div><div class="actions">${status(item.destination)}
          ${status(item.forwarded_at ? "approved" : item.reply ? "published" : "pending",item.forwarded_at ? "已登记转报" : item.reply ? "已回复" : "待处理")}</div></div>
        <p class="preserve">${esc(item.body)}</p>${item.reply ? `<p class="note preserve">主管部门回复 · ${esc(item.reply)}</p>` : ""}
        ${item.forwarded_at ? `<p class="note preserve">转报登记 ${showDate(item.forwarded_at)} · ${esc(item.forwarding_note)}</p>` : ""}
        ${admin ? `<div class="actions end"><button class="btn outline" data-suggestion-action="reply">${item.reply ? "更新回复" : "回复"}</button>
          ${item.destination==="national" ? '<button class="btn outline" data-suggestion-action="export">导出建议</button>' : ""}
          ${item.destination==="national" && !item.forwarded_at ? '<button class="btn primary" data-suggestion-action="forward">登记转报</button>' : ""}
        </div>` : ""}</article>`).join("") : empty("暂无建议")),admin ? tabs(adminTabs,"suggestions") : "");
    main.querySelector("#suggest")?.addEventListener("click", () => modal("提交改进建议",
        select("destination","建议对象",[["local","本平台"],["national","国家平台"]],"local") + input("subject","标题","",{max:120}) +
        area("body","建议内容","",4000),"提交",async values => {
            await api("/suggestions",values); dialog.close(); toast("建议已提交"); render();
        }));
    main.querySelectorAll("[data-suggestion-action]").forEach(button => button.onclick = () => {
        const item = rows.find(row => row.id===Number(button.closest("[data-suggestion]").dataset.suggestion));
        const action = button.dataset.suggestionAction;
        if (action==="export") {
            const text = ["国家平台改进建议",item.subject,`提交时间 ${item.created_at}`,item.body].join("\r\n\r\n");
            const url = URL.createObjectURL(new Blob([text],{type:"text/plain;charset=utf-8"}));
            const a = Object.assign(document.createElement("a"),{href:url,download:`国家平台建议-${item.id}.txt`});
            a.click();
            setTimeout(() => URL.revokeObjectURL(url),1000);
            return;
        }
        modal(action==="reply" ? "回复建议" : "登记国家平台转报",
            action==="reply" ? area("reply","回复内容",item.reply,1000) :
                '<p class="muted">已通过线下或国家平台渠道转报后，在此登记渠道与凭证。</p>' + area("note","转报渠道及凭证","",500),
            "保存",async values => {
                await api(`/suggestions/${item.id}/respond`,{action,...values});
                dialog.close(); toast("处理记录已保存"); render();
            });
    });
}

async function render() {
    const ticket = ++state.generation;
    try {
        const [me,meta] = await Promise.all([api("/me"),api("/meta")]);
        if (ticket !== state.generation) return;
        state.me = me;
        state.meta = meta;
        headerView();
        const route = routeNow();
        const [root,id,day] = route.split("/");
        const role = me.account?.role;
        if (route==="catalog") return catalogView(ticket);
        if (root==="equipment" && /^\d+$/.test(id || "")) return await equipmentView(id,day,ticket);
        if (route==="announcements") return await announcementsView(false,ticket);
        if (!role) {
            page("需要登录","登录后即可查看此页面。",'<button class="btn primary" id="page-login">登录平台</button>');
            main.querySelector("#page-login").onclick = () => login(route);
            return;
        }
        const handlers = {
            "assistant":[role,() => assistantView()],
            "my-bookings":["user",() => bookingsView(false,ticket)],
            "unit":["unit",() => bookingsView(true,ticket)],
            "unit/equipment":["unit",() => submissionsView(false,ticket)],
            "unit/maintenance":["unit",() => maintenanceView(ticket)],
            "unit/labs":["unit",() => unitsOrLabsView(false,ticket)],
            "admin":["admin",() => statsView(ticket)],
            "admin/audit":["admin",() => submissionsView(true,ticket)],
            "admin/accounts":["admin",() => accountsView(ticket)],
            "admin/units":["admin",() => unitsOrLabsView(true,ticket)],
            "admin/news":["admin",() => announcementsView(true,ticket)]
        };
        if (route==="suggestions") return await suggestionsView(ticket);
        if (Object.hasOwn(handlers,route) && handlers[route][0]===role) return await handlers[route][1]();
        page("页面不可用","请从导航选择当前账号可用的页面。",'<a class="btn primary" href="#catalog">返回仪器大厅</a>');
    } catch (error) {
        if (ticket===state.generation) page("加载失败",error.message,'<a class="btn outline" href="#catalog">返回仪器大厅</a>');
    }
}

window.addEventListener("hashchange", () => {
    state.bookingPage = 1;
    if (dialog.open) dialog.close();
    window.scrollTo(0,0);
    render();
});
render();

function assistantView() {
    const kind = state.me.account.role;
    const examples = kind === "unit" ? [
        "明天上午9点到11点安排本单位设备维护，原因是定期校准",
        "帮我查看本单位预约"
    ] : kind === "user" ? [
        "我想观察金属表面的微观形貌，推荐设备",
        "帮我预约 SM-001，下周一上午10点，用1小时，目的是观察金属表面形貌",
        "SM-001 最近什么时候可以预约？", "查看我的预约"
    ] : ["怎样审核并发布设备？", "设备利用率如何计算？"];
    page("AI 助手", "用自然语言查找设备、查询开放时间或准备操作。请勿输入个人隐私或未公开的实验数据。",
        `<section class="panel section-panel assistant-panel">
            <form class="form" id="assistant-form">
                ${area("message","你想做什么？","",600)}
                <div class="actions assistant-examples">${examples.map(example => `<button type="button" class="btn outline" data-example="${esc(example)}">${esc(example)}</button>`).join("")}</div>
                <p class="form-error" role="alert"></p><div class="actions end"><button type="submit" class="btn primary">发送</button></div>
            </form>
            <div id="assistant-result" aria-live="polite"></div>
        </section>`);
    const container = main.querySelector(".assistant-panel");
    const output = container.querySelector("#assistant-result");
    container.querySelectorAll("[data-example]").forEach(button => button.onclick = () => {
        const field = container.querySelector("[name=message]");
        field.value = button.dataset.example;
        field.focus();
    });
    bindForm(container, async values => {
        output.textContent = "正在查询目录并整理需求…";
        try {
            const result = await api("/assistant",values);
            if (output.isConnected) showAssistantResult(output,result);
        } catch (error) {
            output.textContent = "";
            throw error;
        }
    });
}

function showAssistantResult(output,result) {
    output.innerHTML = `<p class="preserve">${esc(result.reply)}</p>
        ${result.equipment.length ? `<ul>${result.equipment.map(e=>`<li><a class="inline-link" href="#equipment/${e.equipment_id}">${esc(e.name)} · ${esc(e.code)}</a> <small class="muted">${esc(e.unit)} · ${esc(e.city)}</small></li>`).join("")}</ul>` : ""}
        ${result.availability ? `<p><b>平台查到的开放时段（北京时间）</b></p>${result.availability.length ?
            `<ul>${result.availability.map(day=>`<li>${day.date} · ${day.free.map(slot=>`${slot.start}–${slot.end}`).join("、")}</li>`).join("")}</ul>` :
            `<p class="muted">${result.availability_date ? `${esc(result.availability_date)} 暂无可预约时段。` : "未来一周暂无可预约时段。"}</p>`}` : ""}
        ${result.link ? `<a class="btn outline" href="#${esc(result.link)}">打开预约列表</a>` : ""}
        ${result.draft && result.equipment.length ? `<button type="button" class="btn primary" id="assistant-draft">检查并填写${result.draft.intent==="book" ? "预约" : "维护"}草稿</button>` : ""}`;
    output.querySelector("#assistant-draft")?.addEventListener("click",()=>assistantDraft(result.draft,result.equipment));
}

function assistantDraft(draft,equipment) {
    const booking = draft.intent === "book";
    const submit = async values => {
        const {equipment_id,purpose,starts,ends,confirmed_ids} = values;
        if (starts >= ends) throw new Error("结束时间须晚于开始时间");
        const path = `/equipment/${equipment_id}/${booking ? "book" : "maintenance"}`;
        const result = await api(path,booking ? {starts,ends,purpose} : {starts,ends,reason:purpose,confirmed_ids});
        if (result.affected) {
            modal("确认受影响预约",`<p>此次维护会取消以下预约，并向申请人显示维护原因。</p><ul>
              ${result.affected.map(row=>`<li>#${row.id} · ${esc(row.applicant)} · ${showDate(row.starts)}–${esc(row.ends.slice(11))}</li>`).join("")}</ul>`,
              "确认维护并取消预约",()=>submit({...values,confirmed_ids:result.affected.map(row=>row.id)}));
            return;
        }
        dialog.close();
        toast(booking ? `预约 #${result.id} 已提交，等待审核` : `维护 #${result.id} 已登记`);
        if (!booking) state.maintenanceDevice = Number(equipment_id);
        location.hash = booking ? "my-bookings" : "unit/maintenance";
    };
    modal(booking ? "确认预约草稿" : "确认维护草稿",
        select("equipment_id","设备",equipment.map(e=>[e.equipment_id,`${e.name} · ${e.code}`]),draft.equipment_id,"请选择设备") +
        `<div class="form-grid">${input("starts","开始时间（北京时间）",draft.starts,{type:"datetime-local"})}
          ${input("ends","结束时间（北京时间）",draft.ends,{type:"datetime-local"})}</div>` +
        area("purpose",booking ? "使用目的" : "维护原因",draft.purpose,booking ? 600 : 460),
        booking ? "确认提交预约" : "确认安排维护",submit);
}
