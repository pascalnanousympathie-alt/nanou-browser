const cache='nanou-static-1',files=['/icons/mark.svg','/icons/192.png','/icons/512.png','/style.css','/app.js','/forecast.js','/manifest.webmanifest'];
self.addEventListener('install',e=>e.waitUntil(caches.open(cache).then(c=>c.addAll(files))));
self.addEventListener('fetch',e=>{let u=new URL(e.request.url);if(u.origin===location.origin&&files.includes(u.pathname)&&e.request.method==='GET')e.respondWith(fetch(e.request).catch(()=>caches.match(e.request)))});
