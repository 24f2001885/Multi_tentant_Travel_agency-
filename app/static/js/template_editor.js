document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('templateEditorForm');
  if (!form) return;

  const titleEl = document.getElementById('templateFormTitle');
  const eventSelect = form.querySelector('[name="event_key"]');
  const customInput = form.querySelector('[name="custom_event_key"]');
  const channelSelect = form.querySelector('[name="channel"]');
  const subjectInput = form.querySelector('[name="subject"]');
  const bodyInput = form.querySelector('[name="body"]');
  const btnLabelInput = form.querySelector('[name="action_button_label"]');
  const btnUrlSelect = form.querySelector('[name="action_button_url_var"]');
  const metaNameInput = form.querySelector('[name="meta_template_name"]');
  const metaCategorySelect = form.querySelector('[name="meta_category"]');
  const metaStatusSelect = form.querySelector('[name="meta_status"]');
  const variantInput = form.querySelector('[name="variant_label"]');
  const footerCheck = form.querySelector('[name="include_policy_footer"]');
  const resetBtn = document.getElementById('templateFormReset');
  const submitBtn = document.getElementById('templateFormSubmit');

  const existingWrap = document.getElementById('existingEventWrap');
  const newWrap = document.getElementById('newEventWrap');
  const modeRadios = form.querySelectorAll('input[name="request_mode"]');
  const defaultTitle = titleEl ? (titleEl.dataset.defaultTitle || titleEl.textContent) : '';

  // Build quick lookup of existing templates rendered on page
  const matrixByKey = {};
  document.querySelectorAll('.js-edit-template').forEach((btn) => {
    try {
      const payload = JSON.parse(btn.dataset.template || '{}');
      if (payload.event_key && payload.channel) {
        matrixByKey[`${payload.event_key}::${payload.channel}`] = payload;
      }
    } catch (_err) {
      // Ignore malformed dataset JSON
    }
  });

  const setSelectValue = (el, val) => {
    if (!el || val == null) return false;
    const match = Array.from(el.options).some((opt) => opt.value === val);
    if (match) {
      el.value = val;
      return true;
    }
    return false;
  };

  const applyPayloadFields = (data) => {
    setSelectValue(channelSelect, data.channel || 'email');
    if (subjectInput) subjectInput.value = data.subject || '';
    if (bodyInput) bodyInput.value = data.body || '';
    if (btnLabelInput) btnLabelInput.value = data.action_button_label || '';
    if (btnUrlSelect) btnUrlSelect.value = data.action_button_url_var || '';
    if (metaNameInput) metaNameInput.value = data.meta_template_name || '';
    if (metaCategorySelect) setSelectValue(metaCategorySelect, data.meta_category || 'utility');
    if (metaStatusSelect) setSelectValue(metaStatusSelect, data.meta_status || 'not_submitted');
    if (variantInput) variantInput.value = data.variant_label || '';
    if (footerCheck && typeof data.include_policy_footer === 'boolean') {
      footerCheck.checked = data.include_policy_footer;
    }
  };

  const setMode = (mode, { loadCurrent = false } = {}) => {
    const isNew = mode === 'request_new';
    modeRadios.forEach((r) => {
      r.checked = r.value === mode;
    });
    if (existingWrap) existingWrap.classList.toggle('d-none', isNew);
    if (newWrap) newWrap.classList.toggle('d-none', !isNew);
    if (eventSelect) {
      eventSelect.disabled = isNew;
      eventSelect.required = !isNew;
    }
    if (customInput) {
      customInput.disabled = !isNew;
      customInput.required = isNew;
      if (!isNew) customInput.value = '';
    }
    if (submitBtn) {
      const updateLabel = submitBtn.dataset.updateLabel || submitBtn.textContent;
      const newLabel = submitBtn.dataset.newLabel || submitBtn.textContent;
      submitBtn.textContent = isNew ? newLabel : updateLabel;
    }
    if (titleEl) {
      if (isNew) {
        titleEl.textContent = titleEl.dataset.newTitle || 'Request New System Event Message';
      } else {
        titleEl.textContent = defaultTitle;
      }
    }
    if (isNew && loadCurrent) {
      if (subjectInput) subjectInput.value = '';
      if (bodyInput) bodyInput.value = '';
      if (btnLabelInput) btnLabelInput.value = '';
      if (btnUrlSelect) btnUrlSelect.value = '';
      if (metaNameInput) metaNameInput.value = '';
      if (variantInput) variantInput.value = '';
      if (customInput) customInput.focus();
    } else if (!isNew && loadCurrent && eventSelect && channelSelect) {
      const existing = matrixByKey[`${eventSelect.value}::${channelSelect.value}`];
      if (existing) applyPayloadFields(existing);
    }
  };

  modeRadios.forEach((radio) => {
    radio.addEventListener('change', () => {
      setMode(radio.value, { loadCurrent: true });
    });
  });

  if (eventSelect) {
    eventSelect.addEventListener('change', () => {
      if (customInput) customInput.value = '';
      const activeMode = form.querySelector('input[name="request_mode"]:checked')?.value || 'update_existing';
      if (activeMode === 'update_existing' && channelSelect) {
        const existing = matrixByKey[`${eventSelect.value}::${channelSelect.value}`];
        if (existing) applyPayloadFields(existing);
      }
    });
  }

  if (channelSelect) {
    channelSelect.addEventListener('change', () => {
      const activeMode = form.querySelector('input[name="request_mode"]:checked')?.value || 'update_existing';
      if (activeMode === 'update_existing' && eventSelect) {
        const existing = matrixByKey[`${eventSelect.value}::${channelSelect.value}`];
        if (existing) applyPayloadFields(existing);
      }
    });
  }

  document.querySelectorAll('.js-edit-template').forEach((btn) => {
    btn.addEventListener('click', () => {
      let data;
      try {
        data = JSON.parse(btn.dataset.template || '{}');
      } catch (_err) {
        return;
      }

      if (eventSelect && customInput) {
        if (setSelectValue(eventSelect, data.event_key)) {
          setMode('update_existing');
        } else {
          setMode('request_new');
          customInput.value = data.event_key || '';
        }
      }
      applyPayloadFields(data);
      if (titleEl) {
        titleEl.textContent = `Editing: ${data.event_key || ''} (${(data.channel || '').toUpperCase()})`;
      }
      form.scrollIntoView({ behavior: 'smooth', block: 'start' });
      if (bodyInput) bodyInput.focus();
    });
  });

  if (resetBtn) {
    resetBtn.addEventListener('click', () => {
      form.reset();
      setMode('update_existing', { loadCurrent: true });
    });
  }

  // Initialize cleanly into update_existing mode
  setMode('update_existing', { loadCurrent: true });
});
