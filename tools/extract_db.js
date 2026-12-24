/*
 * Extract the Échiquier equipment database (sensors, weapons, platforms, labels)
 * from the game's own JavaScript and print it as JSON.
 *
 * Runs on Node.js or on JavaScriptCore (`jsc`, shipped with every macOS):
 *
 *   node tools/extract_db.js "<game>/Contents/Resources/web" > database.json
 *   jsc  tools/extract_db.js -- "<game>/Contents/Resources/web" > database.json
 *
 * The English build (web/en/js/db.js) is the reference; names from the French
 * build (web/fr/js/db.js) are merged in as `name_fr`.
 * Use tools/extract_db.sh, which picks a runtime and writes the file for you.
 */
'use strict';

var IS_NODE = typeof process !== 'undefined' && process.versions && process.versions.node;
var ARGS = IS_NODE ? process.argv.slice(2) : (typeof arguments !== 'undefined' ? Array.prototype.slice.call(arguments) : []);
var readText = IS_NODE ? function (p) { return require('fs').readFileSync(p, 'utf8'); } : function (p) { return readFile(p); };
var out = IS_NODE ? function (s) { process.stdout.write(s + '\n'); } : function (s) { print(s); };

if (!ARGS.length) throw new Error('usage: extract_db.js <path to the game\'s web/ folder>');
var WEB = ARGS[0].replace(/\/+$/, '');

function loadDb(lang) {
  var src = readText(WEB + '/' + lang + '/js/db.js');
  // since 1.2 the game adds equipment in db2.js; its helper reads the LANG constant
  try { src = 'var LANG = "' + lang + '";\n' + src + '\n;' + readText(WEB + '/' + lang + '/js/db2.js').replace(/^'use strict';/, ''); } catch (e) { }
  // db.js only declares constants and one helper: evaluate them in a function scope and return the tables
  var f = new Function(src + '\n;return { SENSORS: SENSORS, WEAPONS: WEAPONS, PLATFORMS: PLATFORMS, CAT_LABEL: CAT_LABEL, WCLS_LABEL: WCLS_LABEL, ROLE_LABEL: ROLE_LABEL };');
  return f();
}

function readVersion() {
  try {
    var plist = readText(WEB + '/../../Info.plist');
    var m = /<key>CFBundleShortVersionString<\/key>\s*<string>([^<]+)<\/string>/.exec(plist);
    return m ? m[1] : null;
  } catch (e) { return null; }
}

var en = loadDb('en');
var fr = null;
try { fr = loadDb('fr'); } catch (e) { fr = null; }

function withFr(table, frTable) {
  var o = {};
  Object.keys(table).sort().forEach(function (k) {
    var v = JSON.parse(JSON.stringify(table[k]));
    if (frTable && frTable[k] && frTable[k].name && frTable[k].name !== v.name) v.name_fr = frTable[k].name;
    if (v.loadouts && frTable && frTable[k] && frTable[k].loadouts) {
      v.loadouts.forEach(function (lo, i) {
        var lf = frTable[k].loadouts[i];
        if (lf && lf.id === lo.id && lf.name !== lo.name) lo.name_fr = lf.name;
      });
    }
    o[k] = v;
  });
  return o;
}

var db = {
  meta: {
    source: 'Échiquier: Theaters of Operations',
    game_version: readVersion(),
    units: { range: 'nautical miles (nm)', speed: 'knots (kts)', altitude: 'feet', fuel: 'kg', burn: 'kg/h', rcs: 'm²', damage: 'damage points (dp)' },
    note: 'Approximate open-source values, simplified for the simulation.'
  },
  sensors: withFr(en.SENSORS, fr && fr.SENSORS),
  weapons: withFr(en.WEAPONS, fr && fr.WEAPONS),
  platforms: withFr(en.PLATFORMS, fr && fr.PLATFORMS),
  labels: {
    categories: { en: en.CAT_LABEL, fr: fr ? fr.CAT_LABEL : null },
    weapon_classes: { en: en.WCLS_LABEL, fr: fr ? fr.WCLS_LABEL : null },
    roles: { en: en.ROLE_LABEL, fr: fr ? fr.ROLE_LABEL : null }
  }
};

out(JSON.stringify(db, null, 1));
