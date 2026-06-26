// Unified homepage controller: drives the project table AND the map from one
// set of filters. Adds marker clustering and county-boundary overlays.
(function () {
  var data = window.__PROJECTS__ || [];
  var counties = window.__COUNTIES__ || {};
  var q = document.getElementById('q');
  var statusSel = document.getElementById('status');
  var stateSel = document.getElementById('stateFilter');
  var tbody = document.getElementById('rows');
  var count = document.getElementById('resultCount');

  var colors = {
    'Operational': '#34d399', 'Under Construction': '#60a5fa',
    'Permitted': '#22d3ee', 'Proposed': '#fbbf24'
  };
  function colorFor(s) { return colors[s] || '#94a3b8'; }
  function badgeClass(s) { return 'badge b-' + s.toLowerCase().replace(/\s+/g, '-'); }
  function fmt(n) { return n == null ? '—' : Number(n).toLocaleString(); }
  function slugify(s) {
    return s.toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  }

  // ---------- map ----------
  var map = null, cluster = null, didInitialFit = false;
  var mapEl = document.getElementById('map');
  if (mapEl && window.L) {
    map = L.map('map', { scrollWheelZoom: false });
    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>',
      maxZoom: 19, subdomains: 'abcd'
    }).addTo(map);

    cluster = L.markerClusterGroup
      ? L.markerClusterGroup({
          showCoverageOnHover: false,
          maxClusterRadius: 50,
          iconCreateFunction: clusterIcon  // color each cluster by its dominant status
        })
      : L.layerGroup();
    map.addLayer(cluster);

    // County boundary overlay (3) — loads if the GIS layer is present.
    fetch((window.__BASE__ || '') + '/data/counties.geojson')
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (geo) {
        if (!geo) return;
        L.geoJSON(geo, {
          style: function () {
            return { color: '#38bdf8', weight: 1, opacity: 0.5, fillColor: '#38bdf8', fillOpacity: 0.04 };
          },
          onEachFeature: function (f, layer) {
            var p = f.properties || {};
            var nm = p.NAME || p.name || '';
            var slug = p.slug || slugify(nm + ' County');
            var c = counties[slug];
            var label = c
              ? (c.name + ' — ' + c.count + ' projects · ' + fmt(c.mw) + ' MW')
              : (nm + ' County');
            layer.bindTooltip(label, { sticky: true });
            layer.on('mouseover', function () { layer.setStyle({ fillOpacity: 0.12, weight: 2 }); });
            layer.on('mouseout', function () { layer.setStyle({ fillOpacity: 0.04, weight: 1 }); });
            if (c) layer.on('click', function () { window.location.href = c.url; });
          }
        }).addTo(map);
      })
      .catch(function () { /* no boundaries available; map still works */ });
  }

  // Build a cluster icon colored by the most common status among its children,
  // sized by how many projects it contains.
  function clusterIcon(cluster) {
    var children = cluster.getAllChildMarkers();
    var tally = {};
    children.forEach(function (m) {
      var s = m.options.status || 'Proposed';
      tally[s] = (tally[s] || 0) + 1;
    });
    var dominant = 'Proposed', best = -1;
    Object.keys(tally).forEach(function (s) { if (tally[s] > best) { best = tally[s]; dominant = s; } });
    var color = colorFor(dominant);
    var n = cluster.getChildCount();
    var size = n < 10 ? 38 : (n < 50 ? 48 : 58);
    var html = '<div class="dc-cluster" style="background:' + color + '33;border-color:' + color +
      ';color:' + color + ';width:' + size + 'px;height:' + size + 'px;line-height:' + (size - 4) + 'px">' +
      n + '</div>';
    return L.divIcon({ html: html, className: 'dc-cluster-wrap', iconSize: [size, size] });
  }

  function markerFor(p) {
    var c = colorFor(p.status);
    var r = Math.max(6, Math.min(22, Math.sqrt(p.capacity_mw || 25)));
    var m = L.circleMarker([p.lat, p.lng], {
      radius: r, color: c, weight: 2, fillColor: c, fillOpacity: 0.45,
      status: p.status  // carried so clusterIcon() can compute the dominant status
    });
    var mw = p.capacity_mw ? fmt(p.capacity_mw) + ' MW · ' : '';
    m.bindPopup('<strong>' + p.name + '</strong><br>' + p.operator + '<br>' +
      mw + p.status + '<br><a href="' + p.url + '">View project →</a>');
    return m;
  }

  function renderTable(rows) {
    if (!tbody) return;
    tbody.innerHTML = rows.map(function (p) {
      return '<tr>' +
        '<td><a href="' + p.url + '">' + p.name + '</a>' +
        '<div style="color:var(--muted);font-size:12px">' + p.county + ', ' + p.state + '</div></td>' +
        '<td><a href="' + p.operator_url + '">' + p.operator + '</a></td>' +
        '<td><span class="' + badgeClass(p.status) + '">' + p.status + '</span></td>' +
        '<td class="num">' + fmt(p.capacity_mw) + ' MW</td>' +
        '</tr>';
    }).join('');
    if (count) count.textContent = rows.length + ' project' + (rows.length === 1 ? '' : 's');
  }

  // (2) one filter pass updates BOTH table and map
  function apply(refit) {
    var term = (q && q.value || '').toLowerCase().trim();
    var st = (statusSel && statusSel.value) || '';
    var stt = (stateSel && stateSel.value) || '';
    var rows = data.filter(function (p) {
      var hay = (p.name + ' ' + p.operator + ' ' + p.county + ' ' + p.state).toLowerCase();
      if (term && hay.indexOf(term) === -1) return false;
      if (st && p.status !== st) return false;
      if (stt && p.state !== stt) return false;
      return true;
    });

    renderTable(rows);

    if (cluster) {
      cluster.clearLayers();
      var pts = [];
      rows.forEach(function (p) {
        if (p.lat != null && p.lng != null) { cluster.addLayer(markerFor(p)); pts.push([p.lat, p.lng]); }
      });
      if (map && pts.length && (refit || !didInitialFit)) {
        map.fitBounds(pts, { padding: [40, 40], maxZoom: 9 });
        didInitialFit = true;
      }
    }
  }

  if (q) q.addEventListener('input', function () { apply(false); });   // typing: don't yank the map
  if (statusSel) statusSel.addEventListener('change', function () { apply(true); });  // dropdown: refit
  if (stateSel) stateSel.addEventListener('change', function () { apply(true); });
  apply(false);
})();
