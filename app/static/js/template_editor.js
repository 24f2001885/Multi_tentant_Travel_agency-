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
  const footerCheck = form.querySelector('[name="include_policy_footer"]');
  const resetBtn = document.getElementById('templateFormReset');
  const defaultTitle = titleEl ? (titleEl.dataset.defaultTitle || titleEl.textContent) : '';

  const setSelectValue = (el, val) => {
    if (!el || val == null) return false;
    const match = Array.from(el.options).some((opt) => opt.value === val);
    if (match) {
      el.value = val;
      return true;
    }
    return false;
  };

  if (eventSelect && customInput) {
    eventSelect.addEventListener('change', () => {
      customInput.value = '';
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
          customInput.value = '';
        } else {
          customInput.value = data.event_key || '';
        }
      }
      setSelectValue(channelSelect, data.channel || 'email');
      if (subjectInput) subjectInput.value = data.subject || '';
      if (bodyInput) bodyInput.value = data.body || '';
      if (btnLabelInput) btnLabelInput.value = data.action_button_label || '';
      if (btnUrlSelect) btnUrlSelect.value = data.action_button_url_var || '';
      if (metaNameInput) metaNameInput.value = data.meta_template_name || '';
      if (metaCategorySelect) setSelectValue(metaCategorySelect, data.meta_category || 'utility');
      if (metaStatusSelect) setSelectValue(metaStatusSelect, data.meta_status || 'not_submitted');
      if (footerCheck && typeof data.include_policy_footer === 'boolean') {
        footerCheck.checked = data.include_policy_footer;
      }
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
      if (customInput) customInput.value = '';
      if (titleEl && defaultTitle) titleEl.textContent = defaultTitle;
    });
  }
});
