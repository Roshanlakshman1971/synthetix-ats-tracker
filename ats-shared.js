(function (global) {
    'use strict';

    const SESSION_KEY = 'synthetix_live_session';
    const RESET_AT_KEY = 'synthetix_workspace_reset_at';
    const LOCAL_VER_KEY = 'synthetix_local_session_version';
    const SYNC_CHANNEL_NAME = 'synthetix_ats_sync';

    const INVALID_XML_RE = /[\x00-\x08\x0B\x0C\x0E-\x1F\x7F\uFFFE\uFFFF]/g;

    function escapeHtml(str) {
        return String(str == null ? '' : str)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function stripInvalidXmlChars(value) {
        if (value == null) return '';
        const text = Array.isArray(value)
            ? value.map((item) => String(item == null ? '' : item).trim()).filter(Boolean).join(', ')
            : String(value);
        return text.replace(INVALID_XML_RE, '');
    }

    function isValidSession(candidate) {
        return Boolean(
            candidate &&
            typeof candidate === 'object' &&
            candidate.eval_before &&
            candidate.eval_after &&
            candidate.tailored
        );
    }

    function nextLocalVersion() {
        let cur = 0;
        try {
            cur = parseInt(localStorage.getItem(LOCAL_VER_KEY) || '0', 10) || 0;
            localStorage.setItem(LOCAL_VER_KEY, String(cur + 1));
        } catch (_) {
            cur = Date.now();
        }
        return cur + 1;
    }

    function getLocalResetAt() {
        let ts = 0;
        try {
            ts = Math.max(ts, Number(localStorage.getItem(RESET_AT_KEY) || 0) || 0);
        } catch (_) { }
        try {
            ts = Math.max(ts, Number(sessionStorage.getItem(RESET_AT_KEY) || 0) || 0);
        } catch (_) { }
        return ts;
    }

    function isSessionNewer(candidate, current) {
        if (!isValidSession(candidate)) return false;
        if (!isValidSession(current)) return true;
        const cTime = Number(candidate.updated_at || 0);
        const curTime = Number(current.updated_at || 0);
        if (cTime !== curTime) return cTime > curTime;
        const cVer = Number(candidate.session_version || 0);
        const curVer = Number(current.session_version || 0);
        return cVer > curVer;
    }

    function broadcastSync(type, payload) {
        if (typeof global.BroadcastChannel !== 'function') return;
        try {
            const ch = new global.BroadcastChannel(SYNC_CHANNEL_NAME);
            ch.postMessage(Object.assign({ type: type, sent_at: Date.now() }, payload || {}));
            ch.close();
        } catch (_) { }
    }

    function saveLocalSession(session, shouldBroadcast) {
        if (!isValidSession(session)) return false;
        const enriched = Object.assign({}, session, {
            updated_at: Number(session.updated_at || Date.now()),
            session_version: Number(session.session_version || nextLocalVersion())
        });
        const serialized = JSON.stringify(enriched);
        let saved = false;
        try {
            localStorage.removeItem(RESET_AT_KEY);
            localStorage.setItem(SESSION_KEY, serialized);
            saved = true;
        } catch (_) { }
        try {
            sessionStorage.removeItem(RESET_AT_KEY);
            sessionStorage.setItem(SESSION_KEY, serialized);
            saved = true;
        } catch (_) { }
        if (shouldBroadcast !== false) {
            broadcastSync('session_updated', {
                updated_at: enriched.updated_at,
                session_version: enriched.session_version
            });
        }
        return saved;
    }

    function loadLocalSession() {
        const resetAt = getLocalResetAt();
        const candidates = [];
        try {
            const rawL = localStorage.getItem(SESSION_KEY);
            if (rawL) {
                const parsed = JSON.parse(rawL);
                if (isValidSession(parsed)) candidates.push(parsed);
            }
        } catch (_) { }
        try {
            const rawS = sessionStorage.getItem(SESSION_KEY);
            if (rawS) {
                const parsed = JSON.parse(rawS);
                if (isValidSession(parsed)) candidates.push(parsed);
            }
        } catch (_) { }
        if (!candidates.length) return null;
        candidates.sort((a, b) => {
            const dt = Number(b.updated_at || 0) - Number(a.updated_at || 0);
            if (dt !== 0) return dt;
            return Number(b.session_version || 0) - Number(a.session_version || 0);
        });
        const best = candidates[0];
        if (resetAt && Number(best.updated_at || 0) <= resetAt) {
            return null;
        }
        return best;
    }

    function clearLocalSession(markReset, resetTimestamp, shouldBroadcast) {
        const ts = Number(resetTimestamp || Date.now());
        try {
            localStorage.removeItem(SESSION_KEY);
            localStorage.removeItem('synthetix_workspace_data');
            if (markReset) {
                localStorage.setItem(RESET_AT_KEY, String(ts));
            } else {
                localStorage.removeItem(RESET_AT_KEY);
            }
        } catch (_) { }
        try {
            sessionStorage.removeItem(SESSION_KEY);
            if (markReset) {
                sessionStorage.setItem(RESET_AT_KEY, String(ts));
            } else {
                sessionStorage.removeItem(RESET_AT_KEY);
            }
        } catch (_) { }
        if (shouldBroadcast !== false) {
            broadcastSync(markReset ? 'session_reset' : 'session_cleared', { reset_at: ts });
        }
        return ts;
    }

    /**
     * Authoritative session resolver:
     * - Over HTTP(S): server /api/latest-session is source of truth; localStorage is fallback.
     * - Over file:// or when server is unreachable: falls back cleanly to localStorage.
     * Returns { session, source, serverReachable, wasReset }.
     */
    async function fetchAuthoritativeSession() {
        const localSession = loadLocalSession();
        const localResetAt = getLocalResetAt();
        const isHttp = Boolean(global.location && String(global.location.protocol || '').startsWith('http'));

        if (!isHttp) {
            return {
                session: localSession,
                source: localSession ? 'local' : 'none',
                serverReachable: false,
                wasReset: !localSession && localResetAt > 0
            };
        }

        try {
            const resp = await fetch('/api/latest-session', { cache: 'no-store' });
            if (!resp.ok) {
                throw new Error('HTTP ' + resp.status);
            }
            const payload = await resp.json();
            const serverSession = payload && isValidSession(payload.session) ? payload.session : null;
            const serverResetAt = Number((payload && payload.reset_at) || 0);

            if (serverSession) {
                // If local browser recorded an explicit reset strictly newer than server session, honor reset
                if (localResetAt > Number(serverSession.updated_at || 0)) {
                    return { session: null, source: 'reset', serverReachable: true, wasReset: true };
                }
                // Pick the freshest between server and local (e.g. if local ran an offline session more recently)
                if (localSession && isSessionNewer(localSession, serverSession)) {
                    return { session: localSession, source: 'local', serverReachable: true, wasReset: false };
                }
                saveLocalSession(serverSession, false);
                return { session: serverSession, source: 'server', serverReachable: true, wasReset: false };
            }

            // Server has no active session (either fresh start or reset)
            if (serverResetAt > 0 && (!localSession || Number(localSession.updated_at || 0) <= serverResetAt)) {
                clearLocalSession(true, serverResetAt, false);
                return { session: null, source: 'server_reset', serverReachable: true, wasReset: true };
            }

            if (localSession && localSession.engine_mode === 'local' && Number(localSession.updated_at || 0) > serverResetAt) {
                return { session: localSession, source: 'local', serverReachable: true, wasReset: false };
            }

            return {
                session: null,
                source: 'none',
                serverReachable: true,
                wasReset: localResetAt > 0 || serverResetAt > 0
            };
        } catch (_) {
            return {
                session: localSession,
                source: localSession ? 'local_fallback' : 'offline',
                serverReachable: false,
                wasReset: !localSession && localResetAt > 0
            };
        }
    }

    function subscribeSyncEvents(callback) {
        if (typeof callback !== 'function') return function () { };
        let channel = null;
        if (typeof global.BroadcastChannel === 'function') {
            try {
                channel = new global.BroadcastChannel(SYNC_CHANNEL_NAME);
                channel.onmessage = function (ev) {
                    callback(ev.data || { type: 'broadcast' });
                };
            } catch (_) {
                channel = null;
            }
        }
        const storageHandler = function (e) {
            if (e.key === SESSION_KEY || e.key === RESET_AT_KEY) {
                callback({ type: e.key === RESET_AT_KEY ? 'session_reset' : 'session_updated' });
            }
        };
        global.addEventListener('storage', storageHandler);
        return function unsubscribe() {
            global.removeEventListener('storage', storageHandler);
            if (channel) {
                try { channel.close(); } catch (_) { }
            }
        };
    }

    function joinNonEmpty(parts, sep) {
        return parts
            .map((p) => stripInvalidXmlChars(p).trim())
            .filter(Boolean)
            .join(sep || ' | ');
    }

    /**
     * Generates a standards-compliant OOXML .docx using JSZip (with styles.xml,
     * document.xml.rels, core.xml, app.xml, and XML 1.0 control-char stripping)
     * so Microsoft Word and Apple Pages open it without any corruption warnings.
     */
    async function buildClientDocxBlob(d) {
        const safe = d || {};
        if (!global.JSZip) {
            const plain = [
                (stripInvalidXmlChars(safe.name || 'Candidate').trim() || 'Candidate').toUpperCase(),
                stripInvalidXmlChars(safe.headline || ''),
                stripInvalidXmlChars(safe.contact_line || ''),
                '',
                'PROFESSIONAL SUMMARY',
                stripInvalidXmlChars(safe.summary || ''),
                '',
                'CORE SKILLS',
                ...Object.entries(safe.core_skills || {}).map(([k, v]) => '- ' + stripInvalidXmlChars(k) + ': ' + stripInvalidXmlChars(v)),
                '',
                'EXPERIENCE',
                ...(safe.experience || []).flatMap((e) => [
                    joinNonEmpty([e.role, e.company, e.dates, e.location], ' | '),
                    ...(e.bullets || []).map((b) => '• ' + stripInvalidXmlChars(b))
                ])
            ].join('\n');
            return { blob: new Blob([plain], { type: 'text/plain;charset=utf-8' }), ext: '.txt' };
        }

        const xmlEscape = (val) => stripInvalidXmlChars(val)
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&apos;');

        const paragraphs = [];
        const addP = (text, bold, italic, sz, color, before, after) => {
            const clean = stripInvalidXmlChars(text);
            let rpr = '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="' + sz + '"/><w:szCs w:val="' + sz + '"/><w:color w:val="' + color + '"/>';
            if (bold) rpr += '<w:b/>';
            if (italic) rpr += '<w:i/>';
            paragraphs.push(
                '<w:p><w:pPr><w:pStyle w:val="Normal"/><w:spacing w:before="' + before + '" w:after="' + after + '"/></w:pPr>' +
                '<w:r><w:rPr>' + rpr + '</w:rPr><w:t xml:space="preserve">' + xmlEscape(clean) + '</w:t></w:r></w:p>'
            );
        };

        const nameVal = stripInvalidXmlChars(safe.name || 'Candidate').trim() || 'Candidate';
        addP(nameVal.toUpperCase(), true, false, 36, '0F172A', 0, 40);
        if (stripInvalidXmlChars(safe.headline || '').trim()) {
            addP(safe.headline, true, false, 23, '1D4ED8', 0, 40);
        }
        if (stripInvalidXmlChars(safe.contact_line || '').trim()) {
            addP(safe.contact_line, false, false, 20, '4B5563', 0, 140);
        }

        if (stripInvalidXmlChars(safe.summary || '').trim()) {
            addP('PROFESSIONAL SUMMARY', true, false, 23, '0F172A', 120, 60);
            addP(safe.summary, false, false, 21, '1F2937', 0, 120);
        }

        const skillEntries = Object.entries(safe.core_skills || {});
        if (skillEntries.length) {
            addP('CORE SKILLS & TECHNICAL COMPETENCIES', true, false, 23, '0F172A', 120, 60);
            skillEntries.forEach(([cat, skills]) => {
                addP('• ' + stripInvalidXmlChars(cat) + ': ' + stripInvalidXmlChars(skills), false, false, 21, '1F2937', 0, 40);
            });
        }

        if (Array.isArray(safe.experience) && safe.experience.length) {
            addP('PROFESSIONAL EXPERIENCE', true, false, 23, '0F172A', 120, 60);
            safe.experience.forEach((exp) => {
                const roleLine = joinNonEmpty([exp.role, exp.company], ' | ');
                if (roleLine) addP(roleLine, true, false, 22, '0F172A', 100, 20);
                const metaLine = joinNonEmpty([exp.dates, exp.location], ' | ');
                if (metaLine) addP(metaLine, false, true, 19, '4B5563', 0, 60);
                (exp.bullets || []).forEach((b) => {
                    const cleanB = stripInvalidXmlChars(b).trim();
                    if (cleanB) addP('• ' + cleanB, false, false, 21, '1F2937', 0, 40);
                });
            });
        }

        if (Array.isArray(safe.achievements) && safe.achievements.length) {
            addP('KEY ACHIEVEMENTS', true, false, 23, '0F172A', 120, 60);
            safe.achievements.forEach((ach) => {
                const cleanA = stripInvalidXmlChars(ach).trim();
                if (cleanA) addP('• ' + cleanA, false, false, 21, '1F2937', 0, 40);
            });
        }

        if (Array.isArray(safe.education) && safe.education.length) {
            addP('EDUCATION', true, false, 23, '0F172A', 120, 60);
            safe.education.forEach((ed) => {
                const cleanE = stripInvalidXmlChars(ed).trim();
                if (cleanE) addP('• ' + cleanE, false, false, 21, '1F2937', 0, 40);
            });
        }

        if (Array.isArray(safe.certifications) && safe.certifications.length) {
            addP('CERTIFICATIONS & COURSES', true, false, 23, '0F172A', 120, 60);
            safe.certifications.forEach((cert) => {
                const cleanC = stripInvalidXmlChars(cert).trim();
                if (cleanC) addP('• ' + cleanC, false, false, 21, '1F2937', 0, 40);
            });
        }

        const langsText = stripInvalidXmlChars(safe.languages || '').trim();
        if (langsText) {
            addP('LANGUAGES', true, false, 23, '0F172A', 120, 60);
            addP(langsText, false, false, 21, '1F2937', 0, 80);
        }

        const docXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' +
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>' +
            paragraphs.join('') +
            '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="864" w:right="936" w:bottom="864" w:left="936"/></w:sectPr>' +
            '</w:body></w:document>';

        const stylesXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
            '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
            '<w:docDefaults><w:rPrDefault><w:rPr>' +
            '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>' +
            '<w:sz w:val="21"/><w:szCs w:val="21"/>' +
            '</w:rPr></w:rPrDefault><w:pPrDefault/></w:docDefaults>' +
            '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">' +
            '<w:name w:val="Normal"/><w:qFormat/></w:style></w:styles>';

        const docRelsXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' +
            '</Relationships>';

        const isoNow = new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
        const corePropsXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" ' +
            'xmlns:dc="http://purl.org/dc/elements/1.1/" ' +
            'xmlns:dcterms="http://purl.org/dc/terms/" ' +
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">' +
            '<dc:title>' + xmlEscape(nameVal) + ' - ATS Optimized Resume</dc:title>' +
            '<dc:creator>Synthetix ATS</dc:creator>' +
            '<dcterms:created xsi:type="dcterms:W3CDTF">' + isoNow + '</dcterms:created>' +
            '<dcterms:modified xsi:type="dcterms:W3CDTF">' + isoNow + '</dcterms:modified>' +
            '</cp:coreProperties>';

        const appPropsXml = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">' +
            '<Application>Synthetix ATS</Application>' +
            '</Properties>';

        const contentTypes = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
            '<Default Extension="xml" ContentType="application/xml"/>' +
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>' +
            '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>' +
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>' +
            '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>' +
            '</Types>';

        const rels = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>' +
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>' +
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>' +
            '</Relationships>';

        const zip = new global.JSZip();
        zip.file('[Content_Types].xml', contentTypes);
        zip.folder('_rels').file('.rels', rels);
        zip.folder('word').file('document.xml', docXml);
        zip.folder('word').file('styles.xml', stylesXml);
        zip.folder('word').folder('_rels').file('document.xml.rels', docRelsXml);
        zip.folder('docProps').file('core.xml', corePropsXml);
        zip.folder('docProps').file('app.xml', appPropsXml);
        const blob = await zip.generateAsync({
            type: 'blob',
            mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        });
        return { blob: blob, ext: '.docx' };
    }

    global.SynthetixShared = {
        SESSION_KEY: SESSION_KEY,
        RESET_AT_KEY: RESET_AT_KEY,
        escapeHtml: escapeHtml,
        stripInvalidXmlChars: stripInvalidXmlChars,
        isValidSession: isValidSession,
        nextLocalVersion: nextLocalVersion,
        getLocalResetAt: getLocalResetAt,
        isSessionNewer: isSessionNewer,
        saveLocalSession: saveLocalSession,
        loadLocalSession: loadLocalSession,
        clearLocalSession: clearLocalSession,
        fetchAuthoritativeSession: fetchAuthoritativeSession,
        subscribeSyncEvents: subscribeSyncEvents,
        buildClientDocxBlob: buildClientDocxBlob
    };
})(typeof window !== 'undefined' ? window : globalThis);
