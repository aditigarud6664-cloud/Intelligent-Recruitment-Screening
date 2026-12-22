document.addEventListener('change',e=>{if(e.target.matches('input[type=file]')){const f=e.target.files[0];if(f&&f.size>5*1024*1024){alert('Maximum file size is 5 MB.');e.target.value='';}}});
