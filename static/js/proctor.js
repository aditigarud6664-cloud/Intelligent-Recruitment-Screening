(() => {
 const form=document.getElementById('assessmentForm'); if(!form)return;
 let violations=0,stream=null,submitted=false,started=false,seconds=Number(document.getElementById('timer').dataset.minutes)*60,resizeTimer=null,lastSize={w:innerWidth,h:innerHeight};
 let faceMissingSince=null, faceDetector=null, faceLoopBusy=false, faceDetectionReady=false;
 const count=document.getElementById('violationCount'),warning=document.getElementById('proctorWarning'),state=document.getElementById('cameraState'),video=document.getElementById('cameraPreview'),gate=document.getElementById('examGate'),startButton=document.getElementById('startExam'),cameraCheck=document.getElementById('cameraCheck'),fullscreenCheck=document.getElementById('fullscreenCheck'),timer=document.getElementById('timer'),faceState=document.getElementById('faceState'),faceCheck=document.getElementById('faceCheck');
 const FACE_GRACE_MS=5000, FACE_SCAN_MS=500;
 function submit(auto=false){if(submitted)return;submitted=true;if(auto)form.querySelectorAll('[required]').forEach(el=>el.required=false);if(stream)stream.getTracks().forEach(t=>t.stop());try{if(document.fullscreenElement)document.exitFullscreen();}catch(e){}form.submit();}
 function flag(reason){if(!started||submitted)return;violations++;count.value=violations;warning.classList.remove('hidden');warning.textContent=`Warning ${violations}/3: ${reason}. Three security warnings will automatically submit your assessment.`;if(violations>=3){warning.textContent='Three security warnings reached. Your assessment is being submitted.';submit(true);}}
 async function enableCamera(){try{if(!navigator.mediaDevices||!navigator.mediaDevices.getUserMedia)throw new Error('Camera API unavailable');if(!stream||!stream.getVideoTracks().some(t=>t.readyState==='live'&&t.enabled))stream=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:640},height:{ideal:480},facingMode:'user'},audio:false});video.srcObject=stream;await video.play();state.textContent='Camera ON';state.classList.add('good');cameraCheck.textContent='Camera: ON ✓';const track=stream.getVideoTracks()[0];track.onended=()=>{state.textContent='Camera disconnected';flag('Camera disconnected');submit(true);};track.onmute=()=>{state.textContent='Camera feed interrupted';flag('Camera feed interrupted');};track.onunmute=()=>{state.textContent='Camera ON';};return true;}catch(e){state.textContent='Camera permission denied';cameraCheck.textContent='Camera: permission denied — allow access and retry';return false;}}
 async function loadFaceDetector(){
   // MediaPipe Face Landmarker; model is downloaded by the browser from Google's public model host.
   const vision=await import('https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14');
   const fileset=await vision.FilesetResolver.forVisionTasks('https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm');
   faceDetector=await vision.FaceLandmarker.createFromOptions(fileset,{baseOptions:{modelAssetPath:'https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task',delegate:'CPU'},runningMode:'VIDEO',numFaces:2,minFaceDetectionConfidence:0.55,minFacePresenceConfidence:0.55,minTrackingConfidence:0.55});
   faceDetectionReady=true;faceCheck.textContent='Face detection: ready ✓';faceState.textContent='Face detection ready';
 }
 async function scanFace(){
   if(!started||submitted||!faceDetector||faceLoopBusy)return;
   if(video.readyState<2)return;
   faceLoopBusy=true;
   try{
     const result=faceDetector.detectForVideo(video,performance.now());
     const faces=result.faceLandmarks?.length||0;
     if(faces===1){faceMissingSince=null;faceState.textContent='One face detected ✓';faceState.classList.add('good');faceCheck.textContent='Face detection: one face visible ✓';warning.classList.add('hidden');}
     else if(faces===0){
       faceState.textContent='Face not visible';faceState.classList.remove('good');faceCheck.textContent='Face detection: face missing';
       if(faceMissingSince===null){faceMissingSince=Date.now();warning.classList.remove('hidden');warning.textContent='Warning: Your face is not visible. Return in front of the camera within 5 seconds or your assessment will be submitted.';}
       else if(Date.now()-faceMissingSince>=FACE_GRACE_MS){warning.textContent='Your face was not visible for 5 seconds. Automatically submitting your assessment.';submit(true);}
     }else{
       faceMissingSince=null;faceState.textContent=`${faces} faces detected`;faceState.classList.remove('good');faceCheck.textContent='Face detection: multiple faces';flag('More than one face detected');
     }
   }catch(e){faceState.textContent='Face detection error';faceCheck.textContent='Face detection: error';warning.classList.remove('hidden');warning.textContent='Face detection encountered an error. Assessment will be submitted to preserve exam security.';submit(true);}
   finally{faceLoopBusy=false;}
 }
 async function beginExam(){startButton.disabled=true;startButton.textContent='Checking camera…';if(!await enableCamera()){startButton.disabled=false;startButton.textContent='Retry camera permission';return;}try{startButton.textContent='Loading face detection…';await loadFaceDetector();if(!document.fullscreenElement)await document.documentElement.requestFullscreen();fullscreenCheck.textContent='Fullscreen: active ✓';gate.classList.add('hidden');form.classList.remove('exam-locked');started=true;startButton.textContent='Assessment started';setInterval(scanFace,FACE_SCAN_MS);}catch(e){console.error('Proctor setup failed:',e);warning.classList.remove('hidden');warning.textContent='Could not initialize face detection or fullscreen. Check your internet connection and browser permissions, then retry.';state.textContent='Proctoring setup incomplete';startButton.disabled=false;startButton.textContent='Retry security check';}}
 startButton.addEventListener('click',beginExam);
 document.addEventListener('visibilitychange',()=>{if(document.hidden)flag('Assessment tab was hidden or changed');});window.addEventListener('blur',()=>flag('Browser window lost focus'));
 document.addEventListener('fullscreenchange',()=>{if(started&&!document.fullscreenElement)flag('Fullscreen mode exited');});
 window.addEventListener('resize',()=>{if(!started||submitted)return;clearTimeout(resizeTimer);resizeTimer=setTimeout(()=>{const dw=Math.abs(innerWidth-lastSize.w),dh=Math.abs(innerHeight-lastSize.h);lastSize={w:innerWidth,h:innerHeight};if(dw>120||dh>100)flag('Exam window size changed (possible split-screen or resize)');},700);});
 document.addEventListener('contextmenu',e=>{if(started){e.preventDefault();flag('Context menu opened');}});document.addEventListener('copy',e=>{if(started){e.preventDefault();flag('Copy action detected');}});document.addEventListener('paste',e=>{if(started){e.preventDefault();flag('Paste action detected');}});
 form.addEventListener('change',()=>{const total=form.querySelectorAll('.question-card').length,answered=form.querySelectorAll('.question-card input:checked').length;document.getElementById('answeredCount').textContent=`${answered} of ${total} answered`;});
 form.addEventListener('submit',e=>{if(!started){e.preventDefault();return;}if(!submitted&&!confirm('Submit your assessment now?')){e.preventDefault();return;}submitted=true;if(stream)stream.getTracks().forEach(t=>t.stop());});
 const timerId=setInterval(()=>{if(!started||submitted)return;seconds--;const m=Math.floor(seconds/60),s=seconds%60;timer.textContent=`${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')}`;if(seconds<=0){clearInterval(timerId);submit(true);}},1000);
})();
