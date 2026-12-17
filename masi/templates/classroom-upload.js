(() => {
  'use strict';
  for (const form of document.querySelectorAll('form[data-classroom-upload]')) {
    form.addEventListener('submit', async event => {
      const file = form.querySelector('input[type="file"]')?.files?.[0];
      if (!file || file.size <= 700 * 1024) return;
      event.preventDefault();
      if (form.dataset.uploadBusy === '1') return;
      const button = form.querySelector('button[type="submit"],input[type="submit"]');
      const status = document.createElement('span');
      status.setAttribute('role','status');
      form.append(status);
      form.dataset.uploadBusy = '1';
      form.setAttribute('aria-busy','true');
      if (button) button.disabled = true;
      const labels = {
        uploading: form.dataset.uploading || (document.documentElement.lang === 'fa' ? 'در حال بارگذاری' : 'Uploading'),
        failure: form.dataset.uploadFailure || (document.documentElement.lang === 'fa' ? 'بارگذاری کامل نشد. اندازه و نوع فایل را بررسی و دوباره تلاش کنید.' : 'Upload could not finish. Check the file type and size and try again.'),
      };
      try {
        const original = new FormData(form);
        let id = '';
        for (let offset=0;offset<file.size;) {
          status.textContent = labels.uploading + ' ' + Math.floor(100*offset/file.size) + '%';
          const body = new FormData();
          for(const key of ['slot','lang','page','csrfmiddlewaretoken']) body.set(key, original.get(key) || '');
          body.set('offset',String(offset));
          body.set('id',id);
          body.set('total',String(file.size));
          body.set('file',file.slice(offset,offset+768*1024),'media-part');
          const response = await fetch('/teacher/public-media/chunk/',{method:'POST',body,credentials:'same-origin'});
          if (!response.ok) throw Error('upload_not_accepted');
          const result = await response.json();
          if(result.done){
            const next=new URL(result.redirect,location.origin);
            if(next.origin!==location.origin) throw Error('invalid_destination');
            location.assign(next);
            return;
          }
          if(!result.id || !Number.isInteger(result.offset) || result.offset<=offset || result.offset>=file.size) throw Error('invalid_offset');
          id=result.id;
          offset=result.offset;
        }
      } catch {
        status.textContent=labels.failure;
        form.dataset.uploadBusy='0';
        form.removeAttribute('aria-busy');
        if (button) button.disabled=false;
      }
    });
  }
})();
