(function () { const chain = new Proxy(function () {}, { get: (_, k) => (k === "then" ? undefined : k === "CircleMarker" ? function () {} : chain), apply: () => chain });
  window.L = chain; window.proj4 = (from, to, xy) => [36.8, -3.5]; })();
