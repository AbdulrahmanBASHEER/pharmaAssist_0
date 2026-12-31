/* The server behind the public page on GitHub Pages (docs/hosting.md): accounts, emailed codes, saved photos and the full assistant.
   Empty, the public page works alone with its demo data. A page that a server serves itself uses that server.
   `?api=http://localhost:8000` points a local copy at another server; the public page ignores it, because the
   address that gets the visitor's sign-in must not come from a link. */
(function(){
 var own='https://pharmaassistant-ps.onrender.com',local=/^(localhost|127\.0\.0\.1|)$/.test(location.hostname),asked='';
 try{asked=new URLSearchParams(location.search).get('api')||''}catch(e){}
 window.PA_API=(local?asked:/\.github\.io$/.test(location.hostname)?own:'').replace(/\/+$/,'');
 window.PA_WAKE=window.PA_API?fetch(window.PA_API+'/api/health',{headers:{Accept:'application/json'}}).then(function(r){return r.ok?r.json():Promise.reject(Error(r.status))}):null;
 if(window.PA_WAKE)window.PA_WAKE.catch(function(){});
})();
