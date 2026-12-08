const KWIKSET_LOCK_MANAGER_CARD_VERSION = "0.2.0";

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
    this._activeCreateType = "permanent";
    this._form = this._defaultForm("permanent");
    this._settingsDraft = null;
    this._expandedUserActions = new Set();
    this._userFilter = "";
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
      this._syncLiveStateFromHass();
      this._updateLiveStateDom();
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
    if (target.name === "user_filter") {
      this._userFilter = target.value;
      const cursor = target.selectionStart;
      this._render();
      requestAnimationFrame(() => {
        const input = this.shadowRoot.querySelector('input[name="user_filter"]');
        if (!input) return;
        input.focus();
        if (cursor !== null && cursor !== undefined) input.setSelectionRange(cursor, cursor);
      });
      return;
    }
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
    if (target.name === "schedule_type") {
      this._activeCreateType = target.value === "permanent" ? "permanent" : "temporary";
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
      this._activeCreateType = "permanent";
      this._form = this._defaultForm("permanent");
      return this._render();
    }
    if (action === "create-temp") {
      this._editingUserId = null;
      this._activeCreateType = "temporary";
      this._form = this._defaultForm("temporary");
      return this._render();
    }
    if (action === "edit" && user) {
      this._editingUserId = user.user_id;
      this._activeCreateType = user.schedule_type === "temporary_date_range" ? "temporary" : "permanent";
      this._form = this._formFromUser(user);
      return this._render();
    }
    if (action === "reset-form") {
      this._editingUserId = null;
      this._activeCreateType = "permanent";
      this._form = this._defaultForm("permanent");
      return this._render();
    }
    if (action === "toggle-user-actions" && userId) {
      const key = String(userId);
      if (this._expandedUserActions.has(key)) {
        this._expandedUserActions.delete(key);
      } else {
        this._expandedUserActions.add(key);
      }
      return this._render();
    }
    if (action === "submit-user") return this._submitUser();
    if (action === "lock") return this._lock();
    if (action === "unlock") return this._unlock();
    if (action === "activate" && user) return this._call("activate_user", { user_id: user.user_id });
    if (action === "deactivate" && user) {
      const name = user.display_name || `User ${user.user_id}`;
      const prompt = this._isCombined()
        ? `Revoke ${name}'s code?\n\nThis lock cannot hold inactive users, so the PIN is removed from the lock. Restoring access later requires entering the PIN again.`
        : `Deactivate ${name}?`;
      if (!confirm(prompt)) return;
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
    if (action === "copy-events") return this._copyAuditLog();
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
    if (this._isCombined()) {
      // Combined-storage locks cannot hold inactive users; a saved PIN is live.
      payload.active = true;
      if (!payload.pin && !this._user(this._editingUserId)?.lock_user_present) {
        this._error = "This lock needs a PIN to put this user back on the lock";
        return this._render();
      }
    }
    if (payload.pin && payload.pin !== payload.confirm_pin) {
      this._error = "PIN and confirmation must match";
      return this._render();
    }
    const result = await this._call("create_or_update_user", { payload });
    if (result) {
      this._editingUserId = null;
      this._activeCreateType = "permanent";
      this._form = this._defaultForm("permanent");
    }
  }

  async _lock() {
    this._busy = true;
    this._render();
    try {
      await this._hass.callService("lock", "lock", {}, { entity_id: this._lockEntity() });
      this._setDisplayedLockState("locked");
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
      this._setDisplayedLockState("unlocked");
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

  async _copyAuditLog() {
    const text = JSON.stringify(this._data?.audit_log || [], null, 2);
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      } else {
        const textarea = this.shadowRoot.querySelector("#audit-log-copy");
        textarea?.focus();
        textarea?.select();
        document.execCommand("copy");
      }
      this._message = "Events copied";
      this._error = "";
    } catch (err) {
      this._error = err?.message || "Copy failed";
    }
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

  _filteredUsers(users) {
    const query = (this._userFilter || "").trim().toLowerCase();
    if (!query) return users;
    return users.filter((user) => {
      const values = [
        user.user_id,
        user.display_name,
        user.category,
        user.user_type,
        user.schedule_type,
        user.schedule_status,
        user.pin_status,
        user.credential_slot,
        user.active ? "active" : "inactive",
      ];
      return values.some((value) => String(value ?? "").toLowerCase().includes(query));
    });
  }

  _lockEntity() {
    return this._data?.config?.lock_entity_id || this.config.lock_entity || "lock.living_room_front_door_lock";
  }

  _syncLiveStateFromHass() {
    if (!this._data || !this._hass) return;
    const entityId = this._lockEntity();
    const stateObj = this._hass.states?.[entityId];
    if (!stateObj) return;
    this._data.lock_state = {
      ...(this._data.lock_state || {}),
      entity_id: entityId,
      state: stateObj.state || "unavailable",
      name: stateObj.attributes?.friendly_name || this._data.lock_state?.name || entityId,
    };
  }

  _setDisplayedLockState(state) {
    if (!this._data) return;
    this._data.lock_state = {
      ...(this._data.lock_state || {}),
      entity_id: this._lockEntity(),
      state,
    };
    this._updateLiveStateDom();
  }

  _updateLiveStateDom() {
    const state = this._data?.lock_state?.state || "unavailable";
    const pill = this.shadowRoot.querySelector("[data-live-lock-state-pill]");
    const text = this.shadowRoot.querySelector("[data-live-lock-state]");
    const icon = this.shadowRoot.querySelector("[data-live-lock-icon]");
    const lockButton = this.shadowRoot.querySelector("[data-live-lock-command='lock']");
    const unlockButton = this.shadowRoot.querySelector("[data-live-lock-command='unlock']");
    if (pill) pill.setAttribute("data-state", state);
    if (text) text.textContent = state;
    if (icon) icon.setAttribute("icon", this._lockIcon(state));
    this._updateLockActionButton(lockButton, "lock", state);
    this._updateLockActionButton(unlockButton, "unlock", state);
  }

  _lockIcon(state) {
    if (state === "locked" || state === "locking") return "mdi:lock";
    if (state === "unlocked" || state === "unlocking") return "mdi:lock-open-variant";
    if (state === "jammed") return "mdi:lock-alert";
    return "mdi:lock-question";
  }

  _isLockActionAvailable(action, state) {
    if (state === "locked") return action === "unlock";
    if (state === "unlocked") return action === "lock";
    return state !== "locking" && state !== "unlocking";
  }

  _updateLockActionButton(button, action, state) {
    if (!button) return;
    const available = this._isLockActionAvailable(action, state);
    button.dataset.available = available ? "true" : "false";
    button.disabled = Boolean(this._busy || !available);
  }

  _render() {
    if (!this.shadowRoot) return;
    const data = this._data;
    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
          min-width: 0;
          max-width: 100%;
          container-type: inline-size;
        }
        ha-card {
          color: var(--primary-text-color);
          background: var(--ha-card-background, var(--card-background-color));
          border-radius: var(--ha-card-border-radius, 8px);
          overflow: hidden;
          max-width: 100%;
        }
        .wrap {
          box-sizing: border-box;
          max-width: 100%;
          min-width: 0;
          overflow: hidden;
          padding: 16px;
          display: grid;
          gap: 14px;
        }
        .top { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
        .top > div:first-child { min-width: 0; }
        h2 { font-size: 20px; line-height: 1.2; margin: 0; letter-spacing: 0; }
        h3 { font-size: 15px; margin: 0 0 10px; letter-spacing: 0; }
        .sub { color: var(--secondary-text-color); font-size: 12px; margin-top: 4px; overflow-wrap: anywhere; }
        .state { display: inline-flex; align-items: center; gap: 6px; max-width: 100%; padding: 5px 8px; border-radius: 999px; background: var(--secondary-background-color); font-size: 12px; text-transform: capitalize; border: 1px solid var(--divider-color); white-space: nowrap; }
        .state[data-state="unlocked"] { background: #7f1d1d; color: #fff4f4; border-color: #b94a48; }
        .state[data-state="locked"] { background: #14532d; color: #f1fff5; border-color: #2f7d46; }
        .state[data-state="jammed"] { background: color-mix(in srgb, var(--error-color, #db4437) 18%, transparent); color: var(--error-color); }
        .state[data-state="unavailable"], .state[data-state="unknown"] { opacity: .72; }
        .toolbar { display: flex; gap: 8px; flex-wrap: wrap; align-items: stretch; min-width: 0; max-width: 100%; overflow: hidden; }
        button {
          max-width: 100%;
          min-width: 0;
          min-height: 36px;
          height: auto;
          border: 1px solid var(--divider-color);
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
          border-radius: 6px;
          padding: 7px 10px;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          gap: 6px;
          font: inherit;
          line-height: 1.15;
          text-align: center;
          white-space: normal;
          cursor: pointer;
        }
        .main-toolbar button { flex: 1 1 136px; }
        .main-toolbar .lock-action { flex-basis: 98px; }
        button.primary { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
        button.lock-action {
          border-color: transparent;
          transition: opacity .18s ease, filter .18s ease, box-shadow .18s ease;
        }
        button.lock-button {
          background: #14532d;
          border-color: #2f7d46;
          color: #f1fff5;
        }
        button.unlock-button {
          background: #7f1d1d;
          border-color: #b94a48;
          color: #fff4f4;
        }
        button.lock-action[data-available="true"] {
          opacity: 1;
          filter: none;
          box-shadow: inset 0 0 0 1px color-mix(in srgb, currentColor 24%, transparent);
        }
        button.lock-action[data-available="false"] {
          opacity: .52;
          filter: saturate(.45);
          color: #b8b8b8;
        }
        button.lock-action[data-available="false"] ha-icon { color: #b8b8b8; }
        button.mode { flex: 1 1 210px; min-width: 0; }
        button.mode:not(.primary) { background: var(--secondary-background-color); color: var(--secondary-text-color); }
        button.danger { color: var(--error-color); }
        button:disabled { cursor: not-allowed; }
        input:focus, select:focus, textarea:focus { outline: 2px solid var(--primary-color); outline-offset: 1px; }
        ha-icon { width: 18px; height: 18px; flex: 0 0 18px; }
        .panel { min-width: 0; max-width: 100%; overflow: hidden; border: 1px solid var(--divider-color); border-radius: 8px; padding: 12px; background: color-mix(in srgb, var(--card-background-color) 88%, var(--primary-background-color)); }
        .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 8px; }
        .stats-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); }
        .metric { min-width: 0; padding: 9px; border-radius: 6px; background: var(--secondary-background-color); }
        .metric.attention { background: #581919; color: #ffe0e0; border: 1px solid #8f3131; }
        .metric.attention span { color: #ffd0d0; }
        .metric b { display: block; font-size: 18px; }
        .metric span { display: block; color: var(--secondary-text-color); font-size: 11px; margin-top: 2px; }
        .caps { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 8px; }
        .cap { min-width: 0; padding: 8px; border-radius: 6px; background: var(--secondary-background-color); font-size: 12px; overflow-wrap: anywhere; }
        .cap strong { display: block; font-size: 11px; color: var(--secondary-text-color); margin-bottom: 2px; }
        .notice, .error, .ok { padding: 9px 10px; border-radius: 6px; font-size: 13px; }
        .notice, .error, .ok { overflow-wrap: anywhere; }
        .notice { background: color-mix(in srgb, var(--warning-color, #f4b400) 14%, transparent); }
        .error { background: color-mix(in srgb, var(--error-color, #db4437) 14%, transparent); color: var(--error-color); }
        .ok { background: color-mix(in srgb, var(--success-color, #0b8043) 14%, transparent); color: var(--success-color, #0b8043); }
        table { width: 100%; border-collapse: collapse; font-size: 13px; }
        th, td { text-align: left; padding: 8px 6px; border-top: 1px solid var(--divider-color); vertical-align: top; }
        th { color: var(--secondary-text-color); font-weight: 600; font-size: 11px; }
        td.actions { white-space: nowrap; }
        td.actions button { min-width: 34px; padding: 7px 8px; margin: 0 2px 4px 0; }
        .action-row td { padding: 10px 6px 12px; background: color-mix(in srgb, var(--secondary-background-color) 42%, transparent); }
        .user-actions { justify-content: flex-start; }
        .user-actions button { flex: 0 1 auto; min-width: 104px; }
        .pill { display: inline-block; border: 1px solid transparent; border-radius: 999px; padding: 3px 7px; background: var(--secondary-background-color); font-size: 11px; text-transform: capitalize; white-space: nowrap; }
        .pill.good { background: #143d2a; color: #d9fbe4; border-color: #2f7d46; }
        .pill.warn { background: #4a3414; color: #ffe9b0; border-color: #75531c; }
        .pill.bad { background: #581919; color: #ffe0e0; border-color: #8f3131; }
        .pill.info { background: #1e3448; color: #dceeff; border-color: #41627f; }
        .form { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 10px; }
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
        textarea.diag-text { min-height: 220px; font-family: monospace; font-size: 12px; white-space: pre; }
        .span2 { grid-column: span 2; }
        .span3 { grid-column: span 3; }
        .check { display: flex; align-items: center; gap: 8px; min-height: 38px; color: var(--primary-text-color); }
        .check input { width: auto; min-height: auto; }
        .days { display: flex; gap: 8px; flex-wrap: wrap; }
        .empty { text-align: center; padding: 18px 8px; }
        .empty .toolbar { justify-content: center; margin-top: 10px; }
        pre { max-height: 260px; overflow: auto; padding: 10px; border-radius: 6px; background: var(--secondary-background-color); font-size: 12px; }
        .desktop-users { min-width: 0; max-width: 100%; overflow-x: auto; }
        .mobile-users { display: none; }
        .user-card { border-top: 1px solid var(--divider-color); padding: 10px 0; }
        .user-card:first-child { border-top: 0; }
        .user-title { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
        .user-card-actions { margin-top: 8px; }
        .user-panel-head { display: flex; align-items: end; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
        .user-panel-head h3 { margin: 0; }
        .user-filter { flex: 1 1 230px; max-width: 360px; }
        .schedule-next { margin-top: 4px; }
        .small { color: var(--secondary-text-color); font-size: 12px; }
        @container (max-width: 760px) {
          .caps, .form { grid-template-columns: repeat(2, minmax(0, 1fr)); }
          .span2, .span3 { grid-column: span 2; }
          .main-toolbar button { flex: 1 1 142px; }
        }
        @container (max-width: 560px) {
          .desktop-users { display: none; }
          .mobile-users { display: block; }
        }
        @container (max-width: 520px) {
          .wrap { padding: 12px; }
          .caps, .form { grid-template-columns: 1fr; }
          .span2, .span3 { grid-column: span 1; }
          .toolbar button { flex: 1 1 100%; }
          .main-toolbar .lock-action { flex: 1 1 calc(50% - 4px); }
          .stats-grid { gap: 6px; }
          .metric { padding: 8px 6px; }
          .metric b { font-size: 16px; }
          .metric span { font-size: 10px; }
        }
        @media (max-width: 760px) {
          .caps, .form { grid-template-columns: repeat(2, minmax(0, 1fr)); }
          .span2, .span3 { grid-column: span 2; }
        }
        @media (max-width: 560px) {
          .wrap { padding: 12px; }
          .caps, .form { grid-template-columns: 1fr; }
          .span2, .span3 { grid-column: span 1; }
          .toolbar button { flex: 1 1 100%; }
          .main-toolbar .lock-action { flex: 1 1 calc(50% - 4px); }
          .stats-grid { gap: 6px; }
          .metric { padding: 8px 6px; }
          .metric b { font-size: 16px; }
          .metric span { font-size: 10px; }
          .desktop-users { display: none; }
          .mobile-users { display: block; }
        }
      </style>
      <ha-card>
        <div class="wrap">
          ${this._renderHeader(data)}
          ${this._error ? `<div class="error">${this._escape(this._error)}</div>` : ""}
          ${this._message ? `<div class="ok">${this._escape(this._message)}</div>` : ""}
          ${this._busy ? `<div class="notice">Working...</div>` : ""}
          ${data ? this._renderUsers(data.users || []) : `<div class="panel">Loading lock manager...</div>`}
          ${data ? this._renderForm() : ""}
          ${data ? this._renderCapabilities(data.capabilities) : ""}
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
          <div class="sub">Card version ${KWIKSET_LOCK_MANAGER_CARD_VERSION} | Backend version ${this._escape(data?.integration_version || "unknown")}</div>
          <div class="sub">
            Last user sync: ${this._formatDate(data?.last_user_refresh_at)}
            ${lastEvent ? ` | Last keypad: ${this._escape(lastEvent.display_name || `User ${lastEvent.user_id || "unknown"}`)}` : ""}
          </div>
        </div>
        <div class="state" data-live-lock-state-pill data-state="${this._escape(state)}">
          <ha-icon data-live-lock-icon icon="${this._lockIcon(state)}"></ha-icon>
          <span data-live-lock-state>${this._escape(state)}</span>
        </div>
      </div>
      <div class="toolbar main-toolbar">
        <button class="lock-action lock-button" data-action="lock" data-live-lock-command="lock" data-available="${this._isLockActionAvailable("lock", state)}" title="Send a lock command to the configured lock." ${this._busy || !this._isLockActionAvailable("lock", state) ? "disabled" : ""}><ha-icon icon="mdi:lock"></ha-icon>Lock</button>
        <button class="lock-action unlock-button" data-action="unlock" data-live-lock-command="unlock" data-available="${this._isLockActionAvailable("unlock", state)}" title="Send an unlock command to the configured lock." ${this._busy || !this._isLockActionAvailable("unlock", state) ? "disabled" : ""}><ha-icon icon="mdi:lock-open-variant"></ha-icon>Unlock</button>
        <button data-action="refresh-users" title="Ask the lock for its current user and PIN-slot list, then update the Users section." ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:account-sync"></ha-icon>Refresh users</button>
        <button data-action="refresh-capabilities" title="Ask Z-Wave JS what this lock supports, including max users, PIN length, user types, and credential rules." ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:clipboard-check-outline"></ha-icon>Capabilities</button>
        <button data-action="reconcile" title="Run the schedule check now instead of waiting for the automatic timer." ${this._busy ? "disabled" : ""}><ha-icon icon="mdi:calendar-sync"></ha-icon>Sync schedules</button>
        <button data-action="toggle-advanced" title="Show or hide advanced diagnostics, configuration, metadata export/import, and event logs."><ha-icon icon="mdi:tune"></ha-icon>Diagnostics</button>
      </div>
      <div class="grid stats-grid">
        <div class="metric"><b>${stats.configured_users || 0}</b><span>Configured users</span></div>
        <div class="metric"><b>${stats.active_users || 0}</b><span>Active users</span></div>
        <div class="metric"><b>${stats.temporary_users || 0}</b><span>Temporary users</span></div>
        <div class="metric ${Number(stats.needs_attention || 0) > 0 ? "attention" : ""}"><b>${stats.needs_attention || 0}</b><span>Needs attention</span></div>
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
          <div class="cap"><strong>User/PIN storage</strong>${this._data?.storage_mode === "combined" ? "Combined (PIN required per user)" : this._data?.storage_mode === "split" ? "Separate users and credentials" : "Not yet detected"}</div>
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
            <button class="mode ${this._activeCreateType === "permanent" ? "primary" : ""}" data-action="create-first" title="Prepare the form for a normal permanent lock user."><ha-icon icon="mdi:account-plus"></ha-icon>Create first permanent user</button>
            <button class="mode ${this._activeCreateType === "temporary" ? "primary" : ""}" data-action="create-temp" title="Prepare the form for a guest with a Home Assistant-managed schedule."><ha-icon icon="mdi:account-clock"></ha-icon>Create temporary guest</button>
            <button data-action="refresh-users" title="Ask the lock for its current user and PIN-slot list."><ha-icon icon="mdi:refresh"></ha-icon>Refresh users</button>
          </div>
        </div>
      `;
    }
    const filteredUsers = this._filteredUsers(users);
    const filter = this._userFilter || "";
    const userCountText = filter.trim()
      ? `Showing ${filteredUsers.length} of ${users.length} users`
      : `${users.length} ${users.length === 1 ? "user" : "users"}`;
    return `
      <div class="panel">
        <div class="user-panel-head">
          <div>
            <h3>Users</h3>
            <div class="small">${userCountText}</div>
          </div>
          <label class="user-filter">Filter users
            <input name="user_filter" type="search" value="${this._escape(filter)}" placeholder="Name, ID, category, status" autocomplete="off" title="Filter users by name, user ID, category, type, schedule, PIN status, or active state.">
          </label>
        </div>
        ${filteredUsers.length ? `
        <div class="desktop-users">
          <table>
            <thead>
              <tr>
                <th>ID</th><th>Name</th><th>Category</th><th>Type</th><th>Active</th><th>PIN</th><th>Schedule</th><th>Last used</th><th>Actions</th>
              </tr>
            </thead>
            <tbody>${filteredUsers.map((user) => this._renderUserRow(user)).join("")}</tbody>
          </table>
        </div>
        <div class="mobile-users">${filteredUsers.map((user) => this._renderUserCard(user)).join("")}</div>
        ` : `<div class="empty small">No users match the current filter.</div>`}
      </div>
    `;
  }

  _renderUserRow(user) {
    const expanded = this._expandedUserActions.has(String(user.user_id));
    return `
      <tr>
        <td>${user.user_id}</td>
        <td>${this._escape(user.display_name || "")}<div class="small">Slot ${user.credential_slot || "none"}</div></td>
        <td>${this._escape(user.category || "Other")}</td>
        <td>${this._escape(user.user_type || "general")}</td>
        <td>${this._activePill(user.active)}</td>
        <td>${this._pinPill(user.pin_status)}</td>
        <td>${this._schedulePill(user.schedule_status)}<div class="small">${this._escape(user.expiration_behavior || "")}</div>${this._nextScheduleLine(user)}</td>
        <td>${this._formatDate(user.last_used_at)}</td>
        <td class="actions">
          <button data-action="toggle-user-actions" data-user-id="${user.user_id}" aria-expanded="${expanded ? "true" : "false"}" title="${expanded ? "Hide actions" : "Show actions"}">
            <ha-icon icon="${expanded ? "mdi:chevron-up" : "mdi:dots-horizontal"}"></ha-icon>${expanded ? "Hide" : "Actions"}
          </button>
        </td>
      </tr>
      ${expanded ? `
        <tr class="action-row">
          <td colspan="9">
            <div class="toolbar user-actions">${this._userButtons(user)}</div>
          </td>
        </tr>
      ` : ""}
    `;
  }

  _renderUserCard(user) {
    const expanded = this._expandedUserActions.has(String(user.user_id));
    return `
      <div class="user-card">
        <div class="user-title">
          <strong>${user.user_id}. ${this._escape(user.display_name || "User")}</strong>
          ${this._schedulePill(user.schedule_status)}
        </div>
        <div class="small">${this._escape(user.category || "Other")} | ${this._escape(user.user_type || "general")} | Slot ${user.credential_slot || "none"}</div>
        ${this._nextScheduleLine(user)}
        <div style="margin:8px 0;">${this._pinPill(user.pin_status)} ${this._activePill(user.active)}</div>
        <div class="toolbar">
          <button data-action="toggle-user-actions" data-user-id="${user.user_id}" aria-expanded="${expanded ? "true" : "false"}">
            <ha-icon icon="${expanded ? "mdi:chevron-up" : "mdi:dots-horizontal"}"></ha-icon>${expanded ? "Hide actions" : "Actions"}
          </button>
        </div>
        ${expanded ? `<div class="toolbar user-actions user-card-actions">${this._userButtons(user)}</div>` : ""}
      </div>
    `;
  }

  _isCombined() {
    return this._data?.storage_mode === "combined";
  }

  _userButtons(user) {
    const destructive = Boolean(this._data?.settings?.destructive_actions_enabled);
    const combined = this._isCombined();
    const activateButton = combined
      ? ""
      : `<button data-action="activate" data-user-id="${user.user_id}" title="Mark this user active on the lock now." ${user.active ? "disabled" : ""}><ha-icon icon="mdi:account-check"></ha-icon>Activate</button>`;
    const deactivateButton = combined
      ? `<button data-action="deactivate" data-user-id="${user.user_id}" title="Remove this user's PIN from the lock. This lock cannot hold inactive users; restore access by editing the user and entering a PIN." ${user.lock_user_present ? "" : "disabled"}><ha-icon icon="mdi:key-remove"></ha-icon>Revoke code</button>`
      : `<button data-action="deactivate" data-user-id="${user.user_id}" title="Mark this user inactive on the lock now." ${user.active ? "" : "disabled"}><ha-icon icon="mdi:account-cancel"></ha-icon>Deactivate</button>`;
    const attention = user.needs_attention && user.last_schedule_error
      ? `<div class="notice span3">${this._escape(user.last_schedule_error)}</div>`
      : "";
    return `
      ${attention}
      <button data-action="edit" data-user-id="${user.user_id}" title="Load this user into the Add/Edit User form."><ha-icon icon="mdi:pencil"></ha-icon>Edit</button>
      ${activateButton}
      ${deactivateButton}
      <button data-action="expire" data-user-id="${user.user_id}" title="Apply this user's expiration behavior immediately."><ha-icon icon="mdi:timer-off"></ha-icon>Expire now</button>
      <button class="danger" data-action="delete-credential" data-user-id="${user.user_id}" title="Delete this user's PIN credential from the lock. Requires destructive actions to be enabled." ${destructive ? "" : "disabled"}><ha-icon icon="mdi:key-remove"></ha-icon>Delete PIN</button>
      <button class="danger" data-action="delete-user" data-user-id="${user.user_id}" title="Delete this user and related metadata. Requires destructive actions to be enabled." ${destructive ? "" : "disabled"}><ha-icon icon="mdi:account-remove"></ha-icon>Delete user</button>
    `;
  }

  _renderForm() {
    const f = this._form;
    const title = this._editingUserId
      ? `Edit User ${this._editingUserId}`
      : this._activeCreateType === "temporary"
        ? "Add Temporary Guest"
        : "Add Permanent User";
    const combined = this._isCombined();
    const combinedNotice = combined
      ? `<div class="notice span3">This lock stores each user and PIN together. A PIN is required to add a user, a saved PIN works immediately, and expiring or revoking removes the PIN from the lock. Future start times and day/time windows are not available.</div>`
      : "";
    const scheduleOptions = combined
      ? ["permanent", "temporary_date_range", "one_time"]
      : ["permanent", "temporary_date_range", "one_time", "contractor", "disabled"];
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
          <label>Schedule<select name="schedule_type">${this._options(scheduleOptions, f.schedule_type)}</select></label>
          ${combinedNotice}
          ${nonAccessWarning}
          ${combined ? "" : `<label class="check"><input type="checkbox" name="active" ${f.active ? "checked" : ""}>Active on lock</label>`}
          <label>PIN<input type="password" name="pin" value="${this._escape(f.pin)}" inputmode="numeric" autocomplete="new-password" placeholder="${this._editingUserId ? "Leave blank to keep" : "4-10 digits"}"></label>
          <label>Confirm PIN<input type="password" name="confirm_pin" value="${this._escape(f.confirm_pin)}" inputmode="numeric" autocomplete="new-password"></label>
          ${scheduleFields}
          ${contractorFields}
          <label class="span3">Notes<textarea name="notes">${this._escape(f.notes)}</textarea></label>
          <div class="toolbar span3">
            <button class="primary" data-action="submit-user" title="Save this user, PIN status, and schedule settings to the lock manager."><ha-icon icon="mdi:content-save"></ha-icon>Save user</button>
            <button data-action="reset-form" title="Clear the form and return to adding a permanent user."><ha-icon icon="mdi:close"></ha-icon>Clear</button>
          </div>
        </div>
      </div>
    `;
  }

  _renderAdvanced(data) {
    const auditLog = JSON.stringify(data.audit_log || [], null, 2);
    return `
      ${this._renderSettings(data)}
      <div class="panel">
        <h3>Diagnostics</h3>
        <div class="toolbar">
          <button data-action="export" title="Download the integration metadata, schedules, diagnostics, and recent events. PINs are not included."><ha-icon icon="mdi:download"></ha-icon>Export metadata</button>
          <button data-action="import" title="Import local metadata such as labels, notes, and schedules. PINs are not imported."><ha-icon icon="mdi:upload"></ha-icon>Import metadata</button>
          <button disabled title="Reserved for future advanced recovery tools."><ha-icon icon="mdi:tools"></ha-icon>Fallback tools disabled</button>
        </div>
        <label class="span3" style="margin-top:10px;">Import JSON<textarea id="metadata-import" placeholder="Paste exported metadata JSON"></textarea></label>
        <h3 style="margin-top:14px;">Raw capabilities</h3>
        <pre>${this._escape(JSON.stringify(data.capabilities, null, 2))}</pre>
        <h3>Raw users</h3>
        <pre>${this._escape(JSON.stringify(data.last_users, null, 2))}</pre>
        <div class="toolbar" style="margin-top:14px;">
          <h3 style="margin:0; flex:1;">Last 50 events</h3>
          <button data-action="copy-events" title="Copy the recent event log for troubleshooting."><ha-icon icon="mdi:content-copy"></ha-icon>Copy events</button>
        </div>
        <textarea id="audit-log-copy" class="diag-text" readonly>${this._escape(auditLog)}</textarea>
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
            <button class="primary" data-action="save-settings" title="Save these local lock-manager configuration settings."><ha-icon icon="mdi:content-save-cog"></ha-icon>Save configuration</button>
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

  _activePill(active) {
    return `<span class="pill ${active ? "good" : "bad"}">${active ? "Active" : "Inactive"}</span>`;
  }

  _schedulePill(status) {
    const normalized = status || "permanent";
    const good = ["permanent", "active_temporary"].includes(normalized);
    const bad = ["disabled", "expired", "needs_attention"].includes(normalized);
    const warn = ["pending_activation", "outside_window"].includes(normalized);
    const cls = good ? "good" : bad ? "bad" : warn ? "warn" : "info";
    return `<span class="pill ${cls}">${this._escape(normalized.replaceAll("_", " "))}</span>`;
  }

  _nextScheduleLine(user) {
    const text = this._nextScheduleAction(user);
    return text ? `<div class="small schedule-next">${this._escape(text)}</div>` : "";
  }

  _nextScheduleAction(user) {
    const type = user.schedule_type || "permanent";
    const status = user.schedule_status || "permanent";
    const start = this._parseDate(user.start_datetime);
    const end = this._parseDate(user.end_datetime);
    const now = Date.now();
    const behavior = this._expirationLabel(user.expiration_behavior);
    const isScheduled = type !== "permanent" || Boolean(start || end);

    if (!isScheduled) return "";
    if (status === "needs_attention") return "Needs attention before the next scheduled change";
    if (status === "expired") return end ? `Expired ${this._formatDateText(end)}` : "Expired";
    if (type === "disabled" || status === "disabled") return "No automatic activation while disabled";
    if (status === "pending_activation" && start) return `Next: activate ${this._formatDateText(start)}`;
    if (!user.active && start && start.getTime() > now) return `Next: activate ${this._formatDateText(start)}`;
    if (end && end.getTime() > now) return `Next: ${behavior} ${this._formatDateText(end)}`;
    if (end && end.getTime() <= now) return `${behavior} was due ${this._formatDateText(end)}`;
    if (type === "contractor") {
      const days = Array.isArray(user.allowed_days) && user.allowed_days.length
        ? user.allowed_days.map((day) => String(day).toUpperCase()).join(", ")
        : "configured days";
      const startTime = user.allowed_start_time || "start time";
      const endTime = user.allowed_end_time || "end time";
      return `Access window: ${days}, ${startTime}-${endTime}`;
    }
    if (status === "outside_window") return "Outside the configured access window";
    return "";
  }

  _parseDate(value) {
    if (!value) return null;
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? null : date;
  }

  _formatDateText(value) {
    const date = value instanceof Date ? value : this._parseDate(value);
    if (!date) return String(value || "");
    return date.toLocaleString();
  }

  _expirationLabel(value) {
    const labels = {
      deactivate_user: "deactivate",
      delete_credential: "delete PIN",
      delete_user: "delete user",
    };
    return labels[value] || "expire";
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

if (!customElements.get("kwikset-lock-manager-card")) {
  customElements.define("kwikset-lock-manager-card", KwiksetLockManagerCard);
}

if (!customElements.get("kwikset-lock-manager-card-debug")) {
  // A constructor can only be registered once, so the debug alias needs its own subclass.
  customElements.define("kwikset-lock-manager-card-debug", class extends KwiksetLockManagerCard {});
}
