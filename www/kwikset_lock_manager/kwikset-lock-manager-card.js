class KwiksetLockManagerCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._data = null;
    this._busy = false;
    this._message = "";
    this._error = "";
    this._showAdvanced = false;
    this._editingUserId = null;
    this._form = this._defaultForm("permanent");
    this._settingsDraft = null;
    this._bound = false;
  }

  static getStubConfig() {
    return {
      type: "custom:kwikset-lock-manager-card",
      lock_entity: "lock.living_room_front_door_lock",
      title: "Front Door Lock Manager",
    };
  }

  setConfig(config) {
    this.config = {
      title: "Front Door Lock Manager",
      lock_entity: "lock.living_room_front_door_lock",
      ...config,
    };
    if (!this._bound) {
      this.shadowRoot.addEventListener("click", (event) => this._handleClick(event));
      this.shadowRoot.addEventListener("input", (event) => this._handleInput(event));
      this.shadowRoot.addEventListener("change", (event) => this._handleInput(event));
      this._bound = true;
    }
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._data && !this._busy) {
      this._load();
    } else {
      this._render();
    }
  }

  getCardSize() {
    return 9;
  }

  _defaultForm(kind) {
    const temporary = kind === "temporary";
    return {
      display_name: "",
      user_id: temporary ? "" : "1",
      category: temporary ? "Temporary guest" : "Family",
      user_type: "general",
      active: !temporary,
      pin: "",
      confirm_pin: "",
      credential_slot: "",
      schedule_type: temporary ? "temporary_date_range" : "permanent",
      start_datetime: "",
      end_datetime: "",
      allowed_days: [],
      allowed_start_time: "",
      allowed_end_time: "",
      expiration_behavior: "deactivate_user",
      notes: "",
    };
  }

  async _load() {
    if (!this._hass) return;
    await this._call("get_data", {}, false);
  }

  async _call(command, extra = {}, showSuccess = true) {
    if (!this._hass) return;
    this._busy = true;
    this._error = "";
    this._message = "";
    this._render();
    try {
      const result = await this._hass.connection.sendMessagePromise({
        type: `kwikset_lock_manager/${command}`,
        config_entry_id: this.config.config_entry_id,
        ...extra,
      });
      if (result && result.config) {
        this._data = result;
        this._settingsDraft = JSON.parse(JSON.stringify(result.settings || {}));
      }
      if (showSuccess) {
        this._message = "Done";
      }
      return result;
    } catch (err) {
      this._error = err?.message || "Action failed";
      return null;
    } finally {
      this._busy = false;
      this._render();
    }
  }

  _handleInput(event) {
    const target = event.target;
    if (!target || !target.name) return;
    if (target.name.startsWith("setting.")) {
      this._updateSettingDraft(target);
      return;
    }
    if (target.name === "allowed_days") {
      const days = new Set(this._form.allowed_days || []);
      if (target.checked) days.add(target.value);
      else days.delete(target.value);
      this._form.allowed_days = Array.from(days);
      return;
    }
    if (target.type === "checkbox") {
      this._form[target.name] = target.checked;
    } else {
      this._form[target.name] = target.value;
    }
    if (target.name === "user_type" || target.name === "schedule_type") {
      this._render();
    }
  }

  async _handleClick(event) {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    const action = button.dataset.action;
    const userId = button.dataset.userId ? Number(button.dataset.userId) : null;
    const user = userId ? this._user(userId) : null;

    if (action === "refresh-users") return this._call("refresh_users");
    if (action === "refresh-capabilities") return this._call("refresh_capabilities");
    if (action === "reconcile") return this._call("reconcile_schedules");
    if (action === "toggle-advanced") {
      this._showAdvanced = !this._showAdvanced;
      return this._render();
    }
    if (action === "create-first") {
      this._editingUserId = null;
      this._form = this._defaultForm("permanent");
      return this._render();
    }
    if (action === "create-temp") {
      this._editingUserId = null;
      this._form = this._defaultForm("temporary");
      return this._render();
    }
    if (action === "edit" && user) {
      this._editingUserId = user.user_id;
      this._form = this._formFromUser(user);
      return this._render();
    }
    if (action === "reset-form") {
      this._editingUserId = null;
      this._form = this._defaultForm("permanent");
      return this._render();
    }
    if (action === "submit-user") return this._submitUser();
    if (action === "lock") return this._lock();
    if (action === "unlock") return this._unlock();
    if (action === "activate" && user) return this._call("activate_user", { user_id: user.user_id });
    if (action === "deactivate" && user) {
      if (!confirm(`Deactivate ${user.display_name || `User ${user.user_id}`}?`)) return;
      return this._call("deactivate_user", { user_id: user.user_id });
    }
    if (action === "expire" && user) {
      if (!confirm(`Expire ${user.display_name || `User ${user.user_id}`} now?`)) return;
      return this._call("expire_user_now", { user_id: user.user_id });
    }
    if (action === "delete-credential" && user) {
      const text = `${user.display_name || "User"}\nUser ID: ${user.user_id}\nCredential slot: ${user.credential_slot || "unknown"}`;
      if (!confirm(`Delete this PIN credential from the lock?\n\n${text}`)) return;
      return this._call("delete_credential", {
        user_id: user.user_id,
        credential_slot: user.credential_slot || undefined,
      });
    }
    if (action === "delete-user" && user) {
      const text = `${user.display_name || "User"}\nUser ID: ${user.user_id}\nCredential slot: ${user.credential_slot || "unknown"}`;
      if (!confirm(`Delete this user and all credentials from the lock and metadata?\n\n${text}`)) return;
      return this._call("delete_user", { user_id: user.user_id });
    }
    if (action === "export") return this._exportMetadata();
    if (action === "import") return this._importMetadata();
    if (action === "save-settings") return this._saveSettings();
  }

  _updateSettingDraft(target) {
    if (!this._settingsDraft) this._settingsDraft = JSON.parse(JSON.stringify(this._data?.settings || {}));
    const parts = target.name.split(".");
    const key = parts[1];
    const index = parts[2] === undefined ? null : Number(parts[2]);
    let value = target.type === "checkbox" ? target.checked : target.value;
    const numeric = ["default_pin_length", "auto_refresh_interval_seconds", "schedule_reconcile_interval_seconds"];
    if (numeric.includes(key) || index !== null) {
      value = Number(value);
    }
    if (index !== null) {
      const range = Array.isArray(this._settingsDraft[key]) ? [...this._settingsDraft[key]] : [1, 250];
      range[index] = value;
      this._settingsDraft[key] = range;
    } else {
      this._settingsDraft[key] = value;
    }
  }

  async _submitUser() {
    const payload = { ...this._form };
    if (this._editingUserId && !payload.user_id) payload.user_id = this._editingUserId;
    if (payload.user_id !== "") payload.user_id = Number(payload.user_id);
    if (payload.credential_slot !== "") payload.credential_slot = Number(payload.credential_slot);
    else delete payload.credential_slot;
    payload.start_datetime = this._localToIso(payload.start_datetime);
    payload.end_datetime = this._localToIso(payload.end_datetime);
    if (!payload.pin) {
      delete payload.pin;
      delete payload.confirm_pin;
    }
    if (!this._editingUserId && !payload.pin) {
      this._error = "PIN is required for a new lock credential";
      return this._render();
    }
    if (payload.pin && payload.pin !== payload.confirm_pin) {
      this._error = "PIN and confirmation must match";
      return this._render();
    }
    const result = await this._call("create_or_update_user", { payload });
    if (result) {
      this._editingUserId = null;
      this._form = this._defaultForm("permanent");
    }
  }

  async _lock() {
    this._busy = true;
    this._render();
    try {
      await this._hass.callService("lock", "lock", {}, { entity_id: this._lockEntity() });
      this._message = "Lock command sent";
    } catch (err) {
      this._error = err?.message || "Lock command failed";
    } finally {
      this._busy = false;
      this._render();
    }
  }

  async _unlock() {
    if (!confirm(`Unlock ${this._lockEntity()}?`)) return;
    this._busy = true;
    this._render();
    try {
      await this._hass.callService("lock", "unlock", {}, { entity_id: this._lockEntity() });
      this._message = "Unlock command sent";
    } catch (err) {
      this._error = err?.message || "Unlock command failed";
    } finally {
      this._busy = false;
      this._render();
    }
  }

  async _exportMetadata() {
    const result = await this._call("export_metadata", {}, false);
    if (!result) return;
    const blob = new Blob([JSON.stringify(result, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "kwikset-lock-manager-metadata.json";
    link.click();
    URL.revokeObjectURL(url);
    this._message = "Metadata exported";
    this._render();
  }

  async _importMetadata() {
    const textarea = this.shadowRoot.querySelector("#metadata-import");
    if (!textarea?.value) return;
    if (!confirm("Import metadata? This updates local labels, notes, and schedules. PINs are not imported.")) return;
    try {
      const metadata = JSON.parse(textarea.value);
      await this._call("import_metadata", { metadata });
    } catch (err) {
      this._error = err?.message || "Import failed";
      this._render();
    }
  }

  async _saveSettings() {
    if (!this._settingsDraft) return;
    await this._call("update_settings", { settings: this._settingsDraft });
  }

  _formFromUser(user) {
    return {
      display_name: user.display_name || "",
      user_id: String(user.user_id || ""),
      category: user.category || "Other",
      user_type: user.user_type || "general",
      active: Boolean(user.active),
      pin: "",
      confirm_pin: "",
      credential_slot: user.credential_slot ? String(user.credential_slot) : "",
      schedule_type: user.schedule_type || "permanent",
      start_datetime: this._isoToLocal(user.start_datetime),
      end_datetime: this._isoToLocal(user.end_datetime),
      allowed_days: user.allowed_days || [],
      allowed_start_time: user.allowed_start_time || "",
      allowed_end_time: user.allowed_end_time || "",
      expiration_behavior: user.expiration_behavior || "deactivate_user",
      notes: user.notes || "",
    };
  }

  _localToIso(value) {
    if (!value) return "";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? value : date.toISOString();
  }

  _isoToLocal(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    const pad = (num) => String(num).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  _user(userId) {
    return (this._data?.users || []).find((user) => Number(user.user_id) === Number(userId));
  }

  _lockEntity() {
    return this._data?.config?.lock_entity_id || this.config.lock_entity || "lock.living_room_front_door_lock";
  }

  _render() {
    if (!this.shadowRoot) return;
    const data = this._data;
    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card {
          color: var(--primary-text-color);
          background: var(--ha-card-background, var(--card-background-color));
          border-radius: var(--ha-card-border-radius, 8px);
          overflow: hidden;
        }
        .wrap { padding: 16px; display: grid; gap: 14px; }
        .top { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
        h2 { font-size: 20px; line-height: 1.2; margin: 0; letter-spacing: 0; }
        h3 { font-size: 15px; margin: 0 0 10px; letter-spacing: 0; }
        .sub { color: var(--secondary-text-color); font-size: 12px; margin-top: 4px; overflow-wrap: anywhere; }
        .state { display: inline-flex; align-items: center; gap: 6px; padding: 5px 8px; border-radius: 999px; background: var(--secondary-background-color); font-size: 12px; text-transform: capitalize; }
        .state[data-state="unlocked"] { background: color-mix(in srgb, var(--warning-color, #f4b400) 18%, transparent); }
        .state[data-state="locked"] { background: color-mix(in srgb, var(--success-color, #0b8043) 16%, transparent); }
        .toolbar { display: flex; gap: 8px; flex-wrap: wrap; }
        button {
          min-height: 36px;
          border: 1px solid var(--divider-color);
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
          border-radius: 6px;
          padding: 0 10px;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          gap: 6px;
          font: inherit;
          cursor: pointer;
        }
        button.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
        button.danger { color: var(--error-color); }
        button:disabled { opacity: .55; cursor: progress; }
        ha-icon { width: 18px; height: 18px; }
        .panel { border: 1px solid var(--divider-color); border-radius: 8px; padding: 12px; background: color-mix(in srgb, var(--card-background-color) 88%, var(--primary-background-color)); }
        .grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
        .metric { min-width: 0; padding: 9px; border-radius: 6px; background: var(--secondary-background-color); }
        .metric b { display: block; font-size: 18px; }
        .metric span { display: block; color: var(--secondary-text-color); font-size: 11px; margin-top: 2px; }
        .caps { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
        .cap { padding: 8px; border-radius: 6px; background: var(--secondary-background-color); font-size: 12px; }
        .cap strong { display: block; font-size: 11px; color: var(--secondary-text-color); margin-bottom: 2px; }
        .notice, .error, .ok { padding: 9px 10px; border-radius: 6px; font-size: 13px; }
        .notice { background: color-mix(in srgb, var(--warning-color, #f4b400) 14%, transparent); }
        .error { background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); color: var(--error-color); }
        .ok { background: color-mix(in srgb, var(--success-color, #0b8043) 14%, transparent); color: var(--success-color, #0b8043); }
        table { width: 100%; border-collapse: collapse; font-size: 13px; }
        th, td { text-align: left; padding: 8px 6px; border-top: 1px solid var(--divider-color); vertical-align: top; }
        th { color: var(--secondary-text-color); font-weight: 600; font-size: 11px; }
        td.actions { white-space: nowrap; }
        td.actions button { min-width: 34px; padding: 0 8px; margin: 0 2px 4px 0; }
        .pill { display: inline-block; border-radius: 999px; padding: 3px 7px; background: var(--secondary-background-color); font-size: 11px; text-transform: capitalize; }
        .pill.warn { background: color-mix(in srgb, var(--warning-color, #f4b400) 15%, transparent); }
        .pill.bad { background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); color: var(--error-color); }
        .form { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
        label { display: grid; gap: 5px; font-size: 12px; color: var(--secondary-text-color); }
        input, select, textarea {
          width: 100%;
          box-sizing: border-box;
          border: 1px solid var(--divider-color);
          border-radius: 6px;
          background: var(--card-background-color);
          color: var(--primary-text-color);
          padding: 9px 10px;
          min-height: 38px;
          font: inherit;
        }
        textarea { min-height: 74px; resize: vertical; }
        .span2 { grid-column: span 2; }
        .span3 { grid-column: span 3; }
        .check { display: flex; align-items: center; gap: 8px; min-height: 38px; color: var(--primary-text-color); }
        .check input { width: auto; min-height: auto; }
        .days { display: flex; gap: 8px; flex-wrap: wrap; }
        .empty { text-align: center; padding: 18px 8px; }
        .empty .toolbar { justify-content: center; margin-top: 10px; }
        pre { max-height: 260px; overflow: auto; padding: 10px; border-radius: 6px; background: var(--secondary-background-color); font-size: 12px; }
        .mobile-users { display: none; }
        .user-card { border-top: 1px solid var(--divider-color); padding: 10px 0; }
        .user-card:first-child { border-top: 0; }
        .user-title { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
        .small { color: var(--secondary-text-color); font-size: 12px; }
        @media (max-width: 900px) {
          .grid, .caps, .form { grid-template-columns: repeat(2, minmax(0, 1fr)); }
          .span2, .span3 { grid-column: span 2; }
          .desktop-users { display: none; }
          .mobile-users { display: block; }
        }
        @media (max-width: 560px) {
          .wrap { padding: 12px; }
          .grid, .caps, .form { grid-template-columns: 1fr; }
          .span2, .span3 { grid-column: span 1; }
          .toolbar button { flex: 1 1 42%; }
        }
      </style>
      <ha-card>
        <div class="wrap">
          ${this._renderHeader(data)}
          ${this._error ? `<div class="error">${this._escape(this._error)}</div>` : ""}
          ${this._message ? `<div class="ok">${this._escape(this._message)}</div>` : ""}
          ${this._busy ? `<div class="notice">Working...</div>` : ""}
          ${data ? this._renderCapabilities(data.capabilities) : `<div class="panel">Loading lock manager...</div>`}
          ${data ? this._renderUsers(data.users || []) : ""}
          ${data ? this._renderForm() : ""}
          ${data && this._showAdvanced ? this._renderAdvanced(data) : ""}
        </div>
      </ha-card>
    `;
  }

  _renderHeader(data) {
    const state = data?.lock_state?.state || "unavailable";
    const stats = data?.stats || {};
    const lastEvent = data?.last_keypad_event;
    return `
      <div class="top">
        <div>
          <h2>${this._escape(this.config.title)}</h2>
          <div class="sub">${this._escape(this._lockEntity())}</div>
          <div class="sub">
            Last user sync: ${this._formatDate(data?.last_user_refresh_at)}
            ${lastEvent ? ` | Last keypad: ${this._escape(lastEvent.display_name || `User ${lastEvent.user_id || "unknown"}`)}` : ""}
          </div>
        </div>
        <div class="state" data-state="${this._escape(state)}">
          <ha-icon icon="${state === "locked" ? "mdi:lock" : "mdi:lock-open-variant"}"></ha-icon>
          ${this._escape(state)}
        </div>
      </div>
      <div class="toolbar">
        <button data-action="lock" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:lock"></ha-icon>Lock</button>
        <button class="danger" data-action="unlock" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:lock-open-variant"></ha-icon>Unlock</button>
        <button data-action="refresh-users" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:account-sync"></ha-icon>Refresh users</button>
        <button data-action="refresh-capabilities" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:clipboard-check-outline"></ha-icon>Capabilities</button>
        <button data-action="reconcile" ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:calendar-sync"></ha-icon>Sync schedules</button>
        <button data-action="toggle-advanced"><ha-icon icon="mdi:tune"></ha-icon>Diagnostics</button>
      </div>
      <div class="grid">
        <div class="metric"><b>${stats.configured_users || 0}</b><span>Configured users</span></div>
        <div class="metric"><b>${stats.active_users || 0}</b><span>Active users</span></div>
        <div class="metric"><b>${stats.temporary_users || 0}</b><span>Temporary users</span></div>
        <div class="metric"><b>${stats.needs_attention || 0}</b><span>Needs attention</span></div>
      </div>
    `;
  }

  _renderCapabilities(capabilities = {}) {
    const pin = capabilities.supported_credential_types?.pin_code || {};
    return `
      <div class="panel">
        <h3>Capability Summary</h3>
        <div class="caps">
          <div class="cap"><strong>User management</strong>${capabilities.supports_user_management ? "Supported" : "Not reported"}</div>
          <div class="cap"><strong>Max users</strong>${capabilities.max_users || 250}</div>
          <div class="cap"><strong>User names on lock</strong>${capabilities.max_user_name_length ? `Up to ${capabilities.max_user_name_length}` : "Not supported"}</div>
          <div class="cap"><strong>User types</strong>${this._escape((capabilities.supported_user_types || ["general", "non_access"]).join(", "))}</div>
          <div class="cap"><strong>Credential rule</strong>${this._escape((capabilities.supported_credential_rules || ["single"]).join(", "))}</div>
          <div class="cap"><strong>PIN length</strong>${pin.min_length || 4}-${pin.max_length || 10} digits</div>
        </div>
        <div class="notice" style="margin-top:10px;">Temporary, contractor, and one-time access is Home Assistant-enforced. Home Assistant must be running and connected to the lock at transition times.</div>
      </div>
    `;
  }

  _renderUsers(users) {
    if (!users.length) {
      return `
        <div class="panel empty">
          <h3>No Lock Users Found</h3>
          <div class="small">The latest Z-Wave JS user sync returned an empty list.</div>
          <div class="toolbar">
            <button class="primary" data-action="create-first"><ha-icon icon="mdi:account-plus"></ha-icon>Create first permanent user</button>
            <button data-action="create-temp"><ha-icon icon="mdi:account-clock"></ha-icon>Create temporary guest</button>
            <button data-action="refresh-users"><ha-icon icon="mdi:refresh"></ha-icon>Refresh users</button>
          </div>
        </div>
      `;
    }
    return `
      <div class="panel">
        <h3>Users</h3>
        <div class="desktop-users">
          <table>
            <thead>
              <tr>
                <th>ID</th><th>Name</th><th>Category</th><th>Type</th><th>Active</th><th>PIN</th><th>Schedule</th><th>Last used</th><th>Actions</th>
              </tr>
            </thead>
            <tbody>${users.map((user) => this._renderUserRow(user)).join("")}</tbody>
          </table>
        </div>
        <div class="mobile-users">${users.map((user) => this._renderUserCard(user)).join("")}</div>
      </div>
    `;
  }

  _renderUserRow(user) {
    return `
      <tr>
        <td>${user.user_id}</td>
        <td>${this._escape(user.display_name || "")}<div class="small">Slot ${user.credential_slot || "none"}</div></td>
        <td>${this._escape(user.category || "Other")}</td>
        <td>${this._escape(user.user_type || "general")}</td>
        <td>${user.active ? "Yes" : "No"}</td>
        <td>${this._pinPill(user.pin_status)}</td>
        <td>${this._schedulePill(user.schedule_status)}<div class="small">${this._escape(user.expiration_behavior || "")}</div></td>
        <td>${this._formatDate(user.last_used_at)}</td>
        <td class="actions">${this._userButtons(user)}</td>
      </tr>
    `;
  }

  _renderUserCard(user) {
    return `
      <div class="user-card">
        <div class="user-title">
          <strong>${user.user_id}. ${this._escape(user.display_name || "User")}</strong>
          ${this._schedulePill(user.schedule_status)}
        </div>
        <div class="small">${this._escape(user.category || "Other")} | ${this._escape(user.user_type || "general")} | Slot ${user.credential_slot || "none"}</div>
        <div style="margin:8px 0;">${this._pinPill(user.pin_status)} <span class="pill">${user.active ? "Active" : "Inactive"}</span></div>
        <div class="toolbar">${this._userButtons(user)}</div>
      </div>
    `;
  }

  _userButtons(user) {
    const destructive = Boolean(this._data?.settings?.destructive_actions_enabled);
    return `
      <button data-action="edit" data-user-id="${user.user_id}" title="Edit"><ha-icon icon="mdi:pencil"></ha-icon></button>
      <button data-action="activate" data-user-id="${user.user_id}" title="Activate"><ha-icon icon="mdi:account-check"></ha-icon></button>
      <button data-action="deactivate" data-user-id="${user.user_id}" title="Deactivate"><ha-icon icon="mdi:account-cancel"></ha-icon></button>
      <button data-action="expire" data-user-id="${user.user_id}" title="Expire now"><ha-icon icon="mdi:timer-off"></ha-icon></button>
      <button class="danger" data-action="delete-credential" data-user-id="${user.user_id}" title="Delete PIN" ${destructive ? "" : "disabled"}><ha-icon icon="mdi:key-remove"></ha-icon></button>
      <button class="danger" data-action="delete-user" data-user-id="${user.user_id}" title="Delete user" ${destructive ? "" : "disabled"}><ha-icon icon="mdi:account-remove"></ha-icon></button>
    `;
  }

  _renderForm() {
    const f = this._form;
    const title = this._editingUserId ? `Edit User ${this._editingUserId}` : "Add User";
    const nonAccessWarning = f.user_type === "non_access"
      ? `<div class="notice span3">Non-access users may not grant normal keypad access. Use this only when you intentionally want event-only behavior.</div>`
      : "";
    const scheduleFields = f.schedule_type === "permanent" || f.schedule_type === "disabled" ? "" : `
      <label>Start datetime<input type="datetime-local" name="start_datetime" value="${this._escape(f.start_datetime)}"></label>
      <label>End datetime<input type="datetime-local" name="end_datetime" value="${this._escape(f.end_datetime)}"></label>
      <label>Expiration behavior
        <select name="expiration_behavior">${this._options(["deactivate_user", "delete_credential", "delete_user"], f.expiration_behavior)}</select>
      </label>
    `;
    const contractorFields = f.schedule_type === "contractor" ? `
      <label class="span2">Allowed days
        <div class="days">
          ${["mon", "tue", "wed", "thu", "fri", "sat", "sun"].map((day) => `
            <span class="check"><input type="checkbox" name="allowed_days" value="${day}" ${(f.allowed_days || []).includes(day) ? "checked" : ""}>${day.toUpperCase()}</span>
          `).join("")}
        </div>
      </label>
      <label>Allowed start<input type="time" name="allowed_start_time" value="${this._escape(f.allowed_start_time)}"></label>
      <label>Allowed end<input type="time" name="allowed_end_time" value="${this._escape(f.allowed_end_time)}"></label>
    ` : "";
    return `
      <div class="panel">
        <h3>${title}</h3>
        <div class="form">
          <label>Display name<input name="display_name" value="${this._escape(f.display_name)}" autocomplete="off"></label>
          <label>User ID<input name="user_id" value="${this._escape(f.user_id)}" inputmode="numeric" placeholder="Auto"></label>
          <label>Credential slot<input name="credential_slot" value="${this._escape(f.credential_slot)}" inputmode="numeric" placeholder="Auto"></label>
          <label>Category<select name="category">${this._options(["Family", "Permanent", "Temporary guest", "Contractor", "Cleaner", "House sitter", "Emergency/neighbor", "Other"], f.category)}</select></label>
          <label>User type<select name="user_type">${this._options(["general", "non_access"], f.user_type)}</select></label>
          <label>Schedule<select name="schedule_type">${this._options(["permanent", "temporary_date_range", "one_time", "contractor", "disabled"], f.schedule_type)}</select></label>
          ${nonAccessWarning}
          <label class="check"><input type="checkbox" name="active" ${f.active ? "checked" : ""}>Active on lock</label>
          <label>PIN<input type="password" name="pin" value="${this._escape(f.pin)}" inputmode="numeric" autocomplete="new-password" placeholder="${this._editingUserId ? "Leave blank to keep" : "4-10 digits"}"></label>
          <label>Confirm PIN<input type="password" name="confirm_pin" value="${this._escape(f.confirm_pin)}" inputmode="numeric" autocomplete="new-password"></label>
          ${scheduleFields}
          ${contractorFields}
          <label class="span3">Notes<textarea name="notes">${this._escape(f.notes)}</textarea></label>
          <div class="toolbar span3">
            <button class="primary" data-action="submit-user"><ha-icon icon="mdi:content-save"></ha-icon>Save user</button>
            <button data-action="reset-form"><ha-icon icon="mdi:close"></ha-icon>Clear</button>
          </div>
        </div>
      </div>
    `;
  }

  _renderAdvanced(data) {
    return `
      ${this._renderSettings(data)}
      <div class="panel">
        <h3>Diagnostics</h3>
        <div class="toolbar">
          <button data-action="export"><ha-icon icon="mdi:download"></ha-icon>Export metadata</button>
          <button data-action="import"><ha-icon icon="mdi:upload"></ha-icon>Import metadata</button>
          <button disabled><ha-icon icon="mdi:tools"></ha-icon>Fallback tools disabled</button>
        </div>
        <label class="span3" style="margin-top:10px;">Import JSON<textarea id="metadata-import" placeholder="Paste exported metadata JSON"></textarea></label>
        <h3 style="margin-top:14px;">Raw capabilities</h3>
        <pre>${this._escape(JSON.stringify(data.capabilities, null, 2))}</pre>
        <h3>Raw users</h3>
        <pre>${this._escape(JSON.stringify(data.last_users, null, 2))}</pre>
        <h3>Last 50 events</h3>
        <pre>${this._escape(JSON.stringify(data.audit_log || [], null, 2))}</pre>
      </div>
    `;
  }

  _renderSettings(data) {
    const s = this._settingsDraft || data.settings || {};
    const range = (key, fallback) => Array.isArray(s[key]) ? s[key] : fallback;
    const permanent = range("permanent_user_range", [1, 9]);
    const emergency = range("emergency_user_range", [10, 19]);
    const temporary = range("temporary_user_range", [20, 49]);
    const advanced = range("advanced_user_range", [50, 250]);
    return `
      <div class="panel" style="margin-bottom:12px;">
        <h3>Configuration</h3>
        <div class="caps" style="margin-bottom:10px;">
          <div class="cap"><strong>Lock</strong>${this._escape(data.config?.lock_entity_id || "")}</div>
          <div class="cap"><strong>Battery</strong>${this._escape(data.config?.battery_entity_id || "Not set")}</div>
          <div class="cap"><strong>Door sensor</strong>${this._escape(data.config?.door_sensor_entity_id || "Not set")}</div>
        </div>
        <div class="form">
          ${this._rangeInputs("Permanent range", "permanent_user_range", permanent)}
          ${this._rangeInputs("Emergency range", "emergency_user_range", emergency)}
          ${this._rangeInputs("Temporary range", "temporary_user_range", temporary)}
          ${this._rangeInputs("Advanced range", "advanced_user_range", advanced)}
          <label>Default PIN length<input name="setting.default_pin_length" type="number" min="4" max="10" value="${this._escape(s.default_pin_length || 6)}"></label>
          <label>Default expiration
            <select name="setting.default_expiration_behavior">${this._options(["deactivate_user", "delete_credential", "delete_user"], s.default_expiration_behavior || "deactivate_user")}</select>
          </label>
          <label>Auto-refresh seconds<input name="setting.auto_refresh_interval_seconds" type="number" min="60" step="60" value="${this._escape(s.auto_refresh_interval_seconds || 300)}"></label>
          <label>Reconcile seconds<input name="setting.schedule_reconcile_interval_seconds" type="number" min="60" step="60" value="${this._escape(s.schedule_reconcile_interval_seconds || 300)}"></label>
          <label class="check"><input type="checkbox" name="setting.notifications_enabled" ${s.notifications_enabled ? "checked" : ""}>Notifications enabled</label>
          <label class="check"><input type="checkbox" name="setting.audit_log_enabled" ${s.audit_log_enabled !== false ? "checked" : ""}>Audit log enabled</label>
          <label class="check"><input type="checkbox" name="setting.advanced_fallback_enabled" ${s.advanced_fallback_enabled ? "checked" : ""}>Advanced fallback enabled</label>
          <label class="check"><input type="checkbox" name="setting.destructive_actions_enabled" ${s.destructive_actions_enabled ? "checked" : ""}>Destructive actions enabled</label>
          <div class="toolbar span3">
            <button class="primary" data-action="save-settings"><ha-icon icon="mdi:content-save-cog"></ha-icon>Save configuration</button>
          </div>
        </div>
      </div>
    `;
  }

  _rangeInputs(label, key, values) {
    return `
      <label>${label} start<input name="setting.${key}.0" type="number" min="1" max="250" value="${this._escape(values[0])}"></label>
      <label>${label} end<input name="setting.${key}.1" type="number" min="1" max="250" value="${this._escape(values[1])}"></label>
    `;
  }

  _pinPill(status) {
    const cls = status === "set" ? "" : status === "needs_sync" ? "bad" : "warn";
    const text = status === "set" ? "PIN set" : status === "not_set" ? "No PIN" : status === "needs_sync" ? "Needs sync" : "Unknown";
    return `<span class="pill ${cls}">${text}</span>`;
  }

  _schedulePill(status) {
    const bad = ["expired", "needs_attention"].includes(status);
    const warn = ["pending_activation", "outside_window", "disabled"].includes(status);
    return `<span class="pill ${bad ? "bad" : warn ? "warn" : ""}">${this._escape((status || "permanent").replaceAll("_", " "))}</span>`;
  }

  _options(values, selected) {
    return values.map((value) => `<option value="${this._escape(value)}" ${value === selected ? "selected" : ""}>${this._escape(value.replaceAll("_", " "))}</option>`).join("");
  }

  _formatDate(value) {
    if (!value) return "Never";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return this._escape(value);
    return date.toLocaleString();
  }

  _escape(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }
}

customElements.define("kwikset-lock-manager-card", KwiksetLockManagerCard);
