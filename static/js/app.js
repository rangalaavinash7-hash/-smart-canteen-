(function () {
  const state = { menu: [], cart: [], selectedCategory: "All", quantities: {}, parcel: {} };
  const money = value => "₹" + Number(value || 0).toLocaleString("en-IN");
  function toast(message) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = message;
    el.classList.add("show");
    setTimeout(() => el.classList.remove("show"), 2200);
  }
  async function api(url, options) {
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Request failed");
    return data;
  }
  async function refreshCart() {
    try {
      const data = await api("/api/cart");
      state.cart = data.items;
      document.querySelectorAll("#cart-count").forEach(el => el.textContent = data.count);
      return data;
    } catch (error) { toast(error.message); return { items: [], total: 0, subtotal: 0, parcel_charges: 0, count: 0 }; }
  }
  function fallbackImage(event) {
    event.target.onerror = null;
    event.target.src = "https://images.unsplash.com/photo-1547592180-85f173990554?auto=format&fit=crop&w=900&q=85";
  }
  function initMenu() {
    const grid = document.getElementById("menu-grid");
    if (!grid) return;
    fetch("/api/menu").then(r => r.json()).then(items => {
      state.menu = items;
      document.getElementById("menu-loading")?.remove();
      renderMenu();
    });
  }
  function renderMenu() {
    const grid = document.getElementById("menu-grid");
    if (!grid) return;
    const search = (document.getElementById("global-search")?.value || "").toLowerCase();
    let items = state.menu.filter(item =>
      (state.selectedCategory === "All" || item.category === state.selectedCategory) &&
      item.name.toLowerCase().includes(search)
    );
    const sort = document.getElementById("sort-menu")?.value || "default";
    if (sort === "price-low") items.sort((a,b) => a.normal_price-b.normal_price);
    if (sort === "price-high") items.sort((a,b) => b.normal_price-a.normal_price);
    if (sort === "name") items.sort((a,b) => a.name.localeCompare(b.name));
    grid.innerHTML = items.map(item => {
      const quantity = state.quantities[item.id] || 1;
      const selection = state.parcel[item.id] || "Normal";
      const parcelControl = item.category === "Breakfast / Tiffin" ? `
        <div class="parcel-selector" data-parcel="${item.id}">
          <button class="${selection==="Normal"?"active":""}" data-selection="Normal">Normal · ${money(item.normal_price)}</button>
          <button class="${selection==="Parcel"?"active":""}" data-selection="Parcel">Parcel · ${money(item.parcel_price)}</button>
        </div>` : "";
      const price = item.category === "Breakfast / Tiffin" && selection === "Parcel" ? item.parcel_price : item.normal_price;
      return `<article class="food-card">
        <div class="food-image-wrap"><img src="${item.image}" alt="${item.name}" onerror="fallbackImage(event)"><span class="availability">Available</span></div>
        <div class="food-body"><span class="category-name">${item.category}</span><div class="food-title-row"><h3>${item.name}</h3><span class="food-price">${money(price)}</span></div>
        ${parcelControl}<div class="card-bottom"><div class="quantity-control" data-quantity="${item.id}"><button data-change="-1">−</button><span>${quantity}</span><button data-change="1">+</button></div><button class="button primary add-button" data-add="${item.id}">Add to Cart</button></div></div>
      </article>`;
    }).join("");
  }
  function bindMenu() {
    document.querySelectorAll(".category-link").forEach(button => button.addEventListener("click", () => {
      document.querySelectorAll(".category-link").forEach(b => b.classList.remove("active"));
      button.classList.add("active");
      state.selectedCategory = button.dataset.category;
      renderMenu();
    }));
    document.querySelectorAll("[data-nav-category]").forEach(link => link.addEventListener("click", () => {
      state.selectedCategory = link.dataset.navCategory;
    }));
    document.getElementById("global-search")?.addEventListener("input", renderMenu);
    document.getElementById("sort-menu")?.addEventListener("change", renderMenu);
    document.getElementById("menu-grid")?.addEventListener("click", async event => {
      const quantityWrap = event.target.closest("[data-quantity]");
      if (quantityWrap) {
        const id = Number(quantityWrap.dataset.quantity);
        const change = Number(event.target.dataset.change || 0);
        state.quantities[id] = Math.max(1, Math.min(20, (state.quantities[id] || 1) + change));
        renderMenu();
      }
      const parcelWrap = event.target.closest("[data-parcel]");
      if (parcelWrap) {
        const id = Number(parcelWrap.dataset.parcel);
        if (event.target.dataset.selection) {
          state.parcel[id] = event.target.dataset.selection;
          renderMenu();
        }
      }
      const add = event.target.closest("[data-add]");
      if (add) {
        const id = Number(add.dataset.add);
        const items = state.cart.map(item => ({ id: item.id, quantity: item.quantity, selection: item.selection }));
        const selection = state.parcel[id] || "Normal";
        const current = items.find(item => item.id === id && item.selection === selection);
        if (current) current.quantity += (state.quantities[id] || 1);
        else items.push({ id, quantity: state.quantities[id] || 1, selection });
        try {
          const data = await api("/api/cart", { method:"POST", headers:{ "Content-Type":"application/json" }, body:JSON.stringify({ items }) });
          state.cart = data.items;
          document.querySelectorAll("#cart-count").forEach(el => el.textContent = data.count);
          document.querySelector("#cart-count")?.animate([{transform:"scale(1)"},{transform:"scale(1.18)"},{transform:"scale(1)"}],{duration:300});
          toast("Added to your cart");
        } catch (error) { toast(error.message); }
      }
    });
  }
  async function initCart() {
    const container = document.getElementById("cart-items");
    if (!container) return;
    const data = await refreshCart();
    renderCart(data);
    document.getElementById("clear-cart")?.addEventListener("click", async () => {
      const data = await api("/api/cart", { method:"DELETE" });
      renderCart(data);
    });
  }
  function renderCart(data) {
    const container = document.getElementById("cart-items");
    if (!container) return;
    document.getElementById("cart-subtotal").textContent = money(data.subtotal);
    document.getElementById("cart-parcel").textContent = money(data.parcel_charges);
    document.getElementById("cart-total").textContent = money(data.total);
    document.getElementById("checkout-link").style.pointerEvents = data.count ? "auto" : "none";
    document.getElementById("checkout-link").style.opacity = data.count ? "1" : ".5";
    if (!data.items.length) {
      container.innerHTML = `<div class="tracking-card"><h3>Your cart is empty</h3><p>Add fresh food from the menu to get started.</p><a class="button primary" href="/">Browse Menu</a></div>`;
      return;
    }
    container.innerHTML = data.items.map(item => {
      const menuItem = state.menu.find(m => m.id === item.id) || {};
      return `<article class="cart-row">
        <img src="${menuItem.image || ""}" alt="${item.item_name}" onerror="fallbackImage(event)">
        <div><h3>${item.item_name}</h3><small>${item.category}${item.category==="Breakfast / Tiffin" ? " · " + item.selection : ""}</small><br><strong>${money(item.unit_price)}</strong></div>
        <div class="quantity-control" data-cart-id="${item.id}" data-cart-selection="${item.selection}"><button data-cart-change="-1">−</button><span>${item.quantity}</span><button data-cart-change="1">+</button></div>
        <button class="remove-button" data-remove="${item.id}" data-remove-selection="${item.selection}" aria-label="Remove">×</button>
      </article>`;
    }).join("");
  }
  async function syncCartItems(items) {
    const data = await api("/api/cart", { method:"POST", headers:{ "Content-Type":"application/json" }, body:JSON.stringify({ items }) });
    state.cart = data.items;
    return data;
  }
  function bindCart() {
    const container = document.getElementById("cart-items");
    if (!container) return;
    fetch("/api/menu").then(r => r.json()).then(async menu => {
      state.menu = menu;
      const data = await refreshCart();
      renderCart(data);
    });
    container.addEventListener("click", async event => {
      const changeWrap = event.target.closest("[data-cart-id]");
      const remove = event.target.closest("[data-remove]");
      let data = await refreshCart();
      let items = data.items.map(item => ({ id:item.id, quantity:item.quantity, selection:item.selection }));
      if (changeWrap) {
        const id = Number(changeWrap.dataset.cartId);
        const selection = changeWrap.dataset.cartSelection;
        const row = items.find(item => item.id === id && item.selection === selection);
        if (row) {
          row.quantity = Math.max(1, row.quantity + Number(event.target.dataset.cartChange || 0));
          data = await syncCartItems(items);
          renderCart(data);
        }
      }
      if (remove) {
        items = items.filter(item => !(item.id === Number(remove.dataset.remove) && item.selection === remove.dataset.removeSelection));
        data = await syncCartItems(items);
        renderCart(data);
      }
    });
  }
  async function initCheckout() {
    const form = document.getElementById("checkout-form");
    if (!form) return;
    const today = new Date();
    const dateInput = form.querySelector('[name="pickup_date"]');
    dateInput.min = today.toISOString().split("T")[0];
    dateInput.value = today.toISOString().split("T")[0];
    const cartData = await refreshCart();
    document.getElementById("checkout-subtotal").textContent = money(cartData.subtotal);
    document.getElementById("checkout-parcel").textContent = money(cartData.parcel_charges);
    document.getElementById("checkout-total").textContent = money(cartData.total);
    document.getElementById("checkout-items").innerHTML = cartData.items.map(item => `<div class="summary-row"><span>${item.quantity} × ${item.item_name}</span><strong>${money(item.item_total)}</strong></div>`).join("");
    async function loadSlots() {
      const slots = await api("/api/slots?date=" + encodeURIComponent(dateInput.value));
      document.getElementById("slot-grid").innerHTML = slots.map((slot, index) => `<button type="button" class="slot-card ${!slot.available?"disabled":""}" data-slot="${slot.slot}" ${!slot.available?"disabled":""}><strong>${slot.slot}</strong><small>${slot.available ? slot.remaining+" spots left":"Full"}</small></button>`).join("");
    }
    loadSlots();
    dateInput.addEventListener("change", loadSlots);
    document.getElementById("slot-grid").addEventListener("click", event => {
      const card = event.target.closest(".slot-card");
      if (!card || card.disabled) return;
      document.querySelectorAll(".slot-card").forEach(el => el.classList.remove("selected"));
      card.classList.add("selected");
    });
    form.querySelector('[name="group_order"]').addEventListener("change", event => document.getElementById("group-label-field").classList.toggle("hidden", !event.target.checked));
    form.addEventListener("submit", async event => {
      event.preventDefault();
      const selected = document.querySelector(".slot-card.selected");
      if (!selected) return toast("Please select a pickup slot");
      const data = Object.fromEntries(new FormData(form).entries());
      data.pickup_slot = selected.dataset.slot;
      data.group_order = form.querySelector('[name="group_order"]').checked;
      data.items = cartData.items.map(item => ({ id:item.id, quantity:item.quantity, selection:item.selection }));
      try {
        const result = await api("/api/checkout", { method:"POST", headers:{ "Content-Type":"application/json" }, body:JSON.stringify(data) });
        form.classList.add("hidden");
        const panel = document.getElementById("upi-payment-panel");
        panel.classList.remove("hidden");
        panel.innerHTML = `<img class="upi-qr" src="${result.qr_data}" alt="UPI payment QR for ${money(result.total)}"><div class="upi-details"><span class="eyebrow">PAY WITH ANY UPI APP</span><h2>Scan & pay the exact amount</h2><p>Scan this QR using PhonePe, Google Pay, Paytm or another UPI app. The amount is included in the QR.</p><p class="upi-vpa">${result.upi_id}</p><p class="upi-total">${money(result.total)}</p><p><strong>Order:</strong> ${result.order_id}<br><strong>Pickup:</strong> ${data.pickup_date} · ${data.pickup_slot}<br><strong>Contact:</strong> ${result.phone_number}<br><strong>Address:</strong> ${result.address}</p><div class="payment-pending">Payment is not auto-confirmed from a QR scan. Save your UPI transaction reference; canteen staff will verify it before marking this order PAID.</div><div class="upi-actions"><a class="button primary" href="${result.upi_uri}">Open UPI app</a><a class="button ghost" href="/track/${result.order_id}">Track order</a></div></div>`;
        window.scrollTo({ top: panel.offsetTop - 90, behavior: "smooth" });
      } catch (error) { toast(error.message); }
    });
  }
  function initTrack() {
    const form = document.getElementById("track-form");
    if (!form) return;
    async function load() {
      const id = document.getElementById("order-id").value.trim();
      if (!id) return;
      try {
        const data = await api("/api/orders/" + encodeURIComponent(id));
        const order = data.order;
        const statuses = ["PENDING","PAID","PREPARING","READY","COLLECTED"];
        let index = statuses.indexOf(order.status);
        if (index < 0) index = 0;
        const result = document.getElementById("tracking-result");
        result.innerHTML = `<article class="tracking-card"><header><div><small>ORDER</small><h3>${order.id}</h3></div><strong>${order.status}</strong></header><div class="tracking-timeline">${statuses.map((status,i)=>`<div class="tracking-step ${i<=index?"done":""}"><span></span>${status}</div>`).join("")}</div><p><strong>Pickup:</strong> ${order.pickup_date} · ${order.pickup_slot}</p><p><strong>Total:</strong> ${money(order.total)} · <strong>WhatsApp:</strong> ${order.whatsapp_status}</p><a class="button primary" href="/receipt/${order.id}">View Receipt</a></article>`;
      } catch (error) { document.getElementById("tracking-result").innerHTML = `<div class="tracking-card">${error.message}</div>`; }
    }
    form.addEventListener("submit", event => { event.preventDefault(); load(); });
    if (document.getElementById("order-id").value) load();
  }
  function initAdmin() {
    const container = document.getElementById("admin-orders");
    if (!container) return;
    const login = document.getElementById("admin-login");
    const content = document.getElementById("admin-content");
    const showLogin = () => {
      login.classList.remove("hidden");
      content.classList.add("hidden");
    };
    const showContent = () => {
      login.classList.add("hidden");
      content.classList.remove("hidden");
    };
    async function loadOrders() {
      const orders = await api("/api/admin/orders");
      container.innerHTML = orders.map(({order,items}) => `<article class="admin-order"><header><div><strong>${order.id}</strong><br><small>${order.student_name} · ${order.roll_number} · ${order.department} · ${order.class_section}</small></div><select class="status-select" data-order-status="${order.id}">${["PENDING","PAID","PREPARING","READY","COLLECTED"].map(s=>`<option ${order.status===s?"selected":""}>${s}</option>`).join("")}</select></header><p><strong>Pickup:</strong> ${order.pickup_date} · ${order.pickup_slot} · <strong>Amount:</strong> ${money(order.total)} · <strong>WhatsApp:</strong> ${order.whatsapp_status}</p><table><thead><tr><th>Item</th><th>Category</th><th>Qty</th><th>Selection</th><th>Total</th></tr></thead><tbody>${items.map(item=>`<tr><td>${item.item_name}</td><td>${item.category}</td><td>${item.quantity}</td><td>${item.category==="Breakfast / Tiffin"?item.selection:"—"}</td><td>${money(item.item_total)}</td></tr>`).join("")}</tbody></table></article>`).join("") || "<div class='tracking-card'>No orders yet.</div>";
    }
    async function loadMenu() {
      const items = await api("/api/menu");
      document.getElementById("admin-menu").innerHTML = `<div class="menu-admin-grid">${items.map(item=>`<article class="menu-admin-card" data-menu-id="${item.id}"><small>${item.category}</small><strong>${item.name}</strong><p>${money(item.normal_price)}${item.parcel_available?" · Parcel "+money(item.parcel_price):""}</p><label><input type="checkbox" ${item.available?"checked":""} data-menu-available> Available</label><textarea data-menu-note placeholder="Admin menu note">${item.admin_note||""}</textarea><button class="button primary" data-save-menu>Save</button></article>`).join("")}</div>`;
    }
    api("/api/admin/orders").then(() => {
      showContent();
      loadOrders();
      loadMenu();
    }).catch(showLogin);
    login.addEventListener("submit", async event => {
      event.preventDefault();
      const password = new FormData(login).get("password");
      try {
        await api("/api/admin/login", { method:"POST", headers:{ "Content-Type":"application/json" }, body:JSON.stringify({ password }) });
        showContent();
        loadOrders();
        loadMenu();
      } catch (error) {
        document.getElementById("admin-login-error").textContent = error.message;
      }
    });
    document.getElementById("admin-logout").addEventListener("click", async () => {
      await api("/api/admin/logout", { method:"POST" });
      showLogin();
    });
    container.addEventListener("change", async event => {
      if (!event.target.dataset.orderStatus) return;
      const status = event.target.value;
      const paymentReference = status === "PAID" ? prompt("Confirm you have checked this payment in the canteen UPI account. Enter its UPI transaction reference:") : "";
      if (status === "PAID" && !paymentReference) {
        loadOrders();
        return;
      }
      try {
        await api("/api/admin/orders/" + event.target.dataset.orderStatus + "/status", { method:"POST", headers:{ "Content-Type":"application/json" }, body:JSON.stringify({ status, payment_reference:paymentReference }) });
        toast("Order status updated");
        loadOrders();
      } catch (error) { toast(error.message); loadOrders(); }
    });
    document.getElementById("admin-menu").addEventListener("click", async event => {
      const button = event.target.closest("[data-save-menu]");
      if (!button) return;
      const card = button.closest("[data-menu-id]");
      await api("/api/admin/menu", { method:"POST", headers:{ "Content-Type":"application/json" }, body:JSON.stringify({ id:Number(card.dataset.menuId), available:card.querySelector("[data-menu-available]").checked, admin_note:card.querySelector("[data-menu-note]").value }) });
      toast("Menu settings saved");
    });
    document.querySelectorAll("[data-admin-tab]").forEach(button => button.addEventListener("click", () => {
      document.querySelectorAll("[data-admin-tab]").forEach(b => b.classList.remove("active"));
      button.classList.add("active");
      document.getElementById("admin-orders").classList.toggle("hidden", button.dataset.adminTab !== "orders");
      document.getElementById("admin-menu").classList.toggle("hidden", button.dataset.adminTab !== "menu");
    }));
  }
  document.querySelector(".menu-toggle")?.addEventListener("click", () => document.querySelector(".nav-links")?.classList.toggle("open"));
  initMenu(); bindMenu(); initCart(); bindCart(); initCheckout(); initTrack(); initAdmin();
  refreshCart();
})();
