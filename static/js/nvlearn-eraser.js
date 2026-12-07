/**
 * NVLearn Native Toolbar Vector Eraser Plugin for Draw.io (ui=kennedy)
 *
 * - Inserts a theme-aware Vector Eraser (E) button immediately after the Freehand pen icon
 *   in ui.toolbar.container (.geToolbar) and below Freehand inside the Insert menu.
 * - Live-syncs active button tint, SVG cursor, and scrub highlight color on Dark/Light toggle.
 * - Scrub-to-erase across vector strokes, arrows, and shapes inside one undoable transaction (Ctrl+Z).
 * - Automatically deactivates when switching to Freehand, any shape/select tool, or pressing Escape.
 */
(function() {
    function isDarkTheme() {
        return (
            (typeof Editor !== 'undefined' && Editor.isDarkMode && Editor.isDarkMode()) ||
            document.body.classList.contains('geDarkMode') ||
            document.documentElement.classList.contains('geDarkMode')
        );
    }

    function buildEraserCursor(dark) {
        var stroke = dark ? '%23f8fafc' : '%231e293b';
        var body = dark ? '%230f172a' : '%23ffffff';
        var svg =
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">' +
            '<path d="M14.5 3.5 20.5 9.5 10.5 19.5 4.5 19.5 2.5 17.5 14.5 3.5Z" ' +
            'fill="' + body + '" stroke="' + stroke + '" stroke-width="1.8" stroke-linejoin="round"/>' +
            '<path d="M9.5 8.5 15.5 14.5" stroke="' + stroke + '" stroke-width="1.5"/>' +
            '<path d="M10.5 19.5 20 19.5" stroke="' + stroke + '" stroke-width="1.8" stroke-linecap="round"/>' +
            '</svg>';
        return 'url("data:image/svg+xml;utf8,' + svg + '") 4 20, crosshair';
    }

    function createEraserSvg() {
        var ns = 'http://www.w3.org/2000/svg';
        var svg = document.createElementNS(ns, 'svg');
        svg.setAttribute('width', '18');
        svg.setAttribute('height', '18');
        svg.setAttribute('viewBox', '0 0 24 24');
        svg.setAttribute('fill', 'none');
        svg.setAttribute('stroke', 'currentColor');
        svg.setAttribute('stroke-width', '2');
        svg.setAttribute('stroke-linecap', 'round');
        svg.setAttribute('stroke-linejoin', 'round');
        svg.style.display = 'block';
        svg.style.pointerEvents = 'none';

        var paths = [
            'm7 21-4.3-4.3c-1-1-1-2.5 0-3.4l9.6-9.6c1-1 2.5-1 3.4 0l5.6 5.6c1 1 1 2.5 0 3.4L13 21',
            'M22 21H7',
            'm5 11 9 9'
        ];
        for (var i = 0; i < paths.length; i++) {
            var p = document.createElementNS(ns, 'path');
            p.setAttribute('d', paths[i]);
            svg.appendChild(p);
        }
        return svg;
    }

    function isEditableTarget(evt) {
        var el = evt && evt.target;
        if (!el || !el.tagName) return false;
        var tag = el.tagName.toUpperCase();
        return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!el.isContentEditable;
    }

    function initEraserPlugin(ui) {
        if (!ui || ui.__nvlearnEraserInitialized) return;
        ui.__nvlearnEraserInitialized = true;

        var graph = ui.editor && ui.editor.graph;
        if (!graph) return;

        var model = graph.getModel();
        var eraserActive = false;
        var isScrubbing = false;
        var lastClientPt = null;
        var eraserBtn = null;

        var prevRubberbandEnabled = null;
        var prevCellsMovable = null;

        var hoveredCells = [];
        var scrubbedSet = [];
        var originalStateMap = new Map();

        function getHighlightColor() {
            return isDarkTheme() ? '#f87171' : '#dc2626';
        }

        function applyButtonAppearance() {
            if (!eraserBtn) return;
            var dark = isDarkTheme();
            if (eraserActive) {
                eraserBtn.classList.add('geActive');
                eraserBtn.setAttribute('aria-pressed', 'true');
                eraserBtn.style.color = dark ? '#f87171' : '#dc2626';
                eraserBtn.style.backgroundColor = dark
                    ? 'rgba(248, 113, 113, 0.22)'
                    : 'rgba(220, 38, 38, 0.14)';
            } else {
                eraserBtn.classList.remove('geActive');
                eraserBtn.setAttribute('aria-pressed', 'false');
                eraserBtn.style.color = '';
                eraserBtn.style.backgroundColor = '';
            }
        }

        function applyCanvasCursor() {
            if (!graph.container) return;
            graph.container.style.cursor = eraserActive ? buildEraserCursor(isDarkTheme()) : '';
        }

        function syncTheme() {
            applyButtonAppearance();
            applyCanvasCursor();
            if (originalStateMap.size > 0) {
                var hl = getHighlightColor();
                originalStateMap.forEach(function(_, cell) {
                    var state = graph.view.getState(cell);
                    if (state && state.style) {
                        state.style[mxConstants.STYLE_OPACITY] = 45;
                        state.style[mxConstants.STYLE_STROKECOLOR] = hl;
                        if (state.style[mxConstants.STYLE_FILLCOLOR] && state.style[mxConstants.STYLE_FILLCOLOR] !== mxConstants.NONE) {
                            state.style[mxConstants.STYLE_FILLCOLOR] = hl;
                        }
                        graph.cellRenderer.redraw(state, true);
                    }
                });
            }
        }

        function highlightCell(cell) {
            if (!cell || originalStateMap.has(cell)) return;
            var state = graph.view.getState(cell);
            if (!state) return;

            var origOpacity = state.style ? state.style[mxConstants.STYLE_OPACITY] : undefined;
            var origStroke = state.style ? state.style[mxConstants.STYLE_STROKECOLOR] : undefined;
            var origFill = state.style ? state.style[mxConstants.STYLE_FILLCOLOR] : undefined;
            originalStateMap.set(cell, {
                opacity: origOpacity,
                stroke: origStroke,
                fill: origFill
            });

            var hl = getHighlightColor();
            if (!state.style) state.style = {};
            state.style[mxConstants.STYLE_OPACITY] = 45;
            state.style[mxConstants.STYLE_STROKECOLOR] = hl;
            if (state.style[mxConstants.STYLE_FILLCOLOR] && state.style[mxConstants.STYLE_FILLCOLOR] !== mxConstants.NONE) {
                state.style[mxConstants.STYLE_FILLCOLOR] = hl;
            }
            graph.cellRenderer.redraw(state, true);
        }

        function restoreCellHighlight(cell) {
            if (!cell || !originalStateMap.has(cell)) return;
            var saved = originalStateMap.get(cell);
            originalStateMap.delete(cell);
            var state = graph.view.getState(cell);
            if (!state || !state.style) return;

            if (saved.opacity === undefined) {
                delete state.style[mxConstants.STYLE_OPACITY];
            } else {
                state.style[mxConstants.STYLE_OPACITY] = saved.opacity;
            }
            if (saved.stroke === undefined) {
                delete state.style[mxConstants.STYLE_STROKECOLOR];
            } else {
                state.style[mxConstants.STYLE_STROKECOLOR] = saved.stroke;
            }
            if (saved.fill === undefined) {
                delete state.style[mxConstants.STYLE_FILLCOLOR];
            } else {
                state.style[mxConstants.STYLE_FILLCOLOR] = saved.fill;
            }
            graph.cellRenderer.redraw(state, true);
        }

        function clearAllHighlights() {
            var cells = Array.from(originalStateMap.keys());
            for (var i = 0; i < cells.length; i++) {
                restoreCellHighlight(cells[i]);
            }
            hoveredCells = [];
        }

        function setHoveredCells(newCells) {
            for (var i = 0; i < hoveredCells.length; i++) {
                var oldCell = hoveredCells[i];
                if (newCells.indexOf(oldCell) === -1 && scrubbedSet.indexOf(oldCell) === -1) {
                    restoreCellHighlight(oldCell);
                }
            }
            for (var j = 0; j < newCells.length; j++) {
                highlightCell(newCells[j]);
            }
            hoveredCells = newCells.slice();
        }

        function setEraserActive(nextActive) {
            var next = Boolean(nextActive);
            if (eraserActive === next) {
                applyButtonAppearance();
                applyCanvasCursor();
                return;
            }
            eraserActive = next;
            if (eraserActive) {
                if (graph.freehand && typeof graph.freehand.isDrawing === 'function' && graph.freehand.isDrawing()) {
                    graph.freehand.stopDrawing();
                }
                graph.stopEditing(false);
                graph.clearSelection();

                if (ui.rubberband && typeof ui.rubberband.isEnabled === 'function') {
                    prevRubberbandEnabled = ui.rubberband.isEnabled();
                    ui.rubberband.setEnabled(false);
                }
                if (typeof graph.isCellsMovable === 'function') {
                    prevCellsMovable = graph.isCellsMovable();
                    graph.setCellsMovable(false);
                }
            } else {
                isScrubbing = false;
                lastClientPt = null;
                scrubbedSet = [];
                clearAllHighlights();

                if (ui.rubberband && prevRubberbandEnabled !== null) {
                    ui.rubberband.setEnabled(prevRubberbandEnabled);
                    prevRubberbandEnabled = null;
                }
                if (prevCellsMovable !== null) {
                    graph.setCellsMovable(prevCellsMovable);
                    prevCellsMovable = null;
                }
            }
            applyButtonAppearance();
            applyCanvasCursor();
        }

        function isDeletableCell(cell) {
            if (!cell) return false;
            if (!model.isVertex(cell) && !model.isEdge(cell)) return false;
            if (cell === graph.getDefaultParent() || cell === model.getRoot()) return false;
            if (typeof graph.isCellLocked === 'function' && graph.isCellLocked(cell)) return false;
            return true;
        }

        function hitTestVectorCells(clientX, clientY) {
            if (!graph.container) return [];
            var pt = mxUtils.convertPoint(graph.container, clientX, clientY);
            if (!pt) return [];

            var offsets = [
                [0, 0],
                [-5, 0], [5, 0], [0, -5], [0, 5],
                [-10, 0], [10, 0], [0, -10], [0, 10],
                [-7, -7], [7, -7], [-7, 7], [7, 7]
            ];
            var found = [];
            for (var i = 0; i < offsets.length; i++) {
                var cell = graph.getCellAt(pt.x + offsets[i][0], pt.y + offsets[i][1]);
                if (isDeletableCell(cell) && found.indexOf(cell) === -1) {
                    found.push(cell);
                }
            }
            return found;
        }

        function collectAlongSegment(x0, y0, x1, y1) {
            var dx = x1 - x0;
            var dy = y1 - y0;
            var dist = Math.sqrt(dx * dx + dy * dy);
            var steps = Math.max(1, Math.ceil(dist / 6));
            for (var s = 0; s <= steps; s++) {
                var t = s / steps;
                var hits = hitTestVectorCells(x0 + dx * t, y0 + dy * t);
                for (var i = 0; i < hits.length; i++) {
                    var c = hits[i];
                    if (scrubbedSet.indexOf(c) === -1) {
                        scrubbedSet.push(c);
                        highlightCell(c);
                    }
                }
            }
        }

        function commitScrubbedDeletion() {
            var toDelete = scrubbedSet.slice();
            scrubbedSet = [];
            clearAllHighlights();

            if (toDelete.length > 0) {
                model.beginUpdate();
                try {
                    graph.removeCells(toDelete, false);
                } finally {
                    model.endUpdate();
                }
            }
        }

        // Register Draw.io action + shortcut (E)
        mxResources.parse('toggleEraser=Eraser');
        var action = ui.actions.addAction('toggleEraser', function() {
            setEraserActive(!eraserActive);
        }, null, null, 'E');
        action.setToggleAction(true);
        action.setSelectedCallback(function() { return eraserActive; });

        if (ui.keyHandler && typeof ui.keyHandler.bindAction === 'function') {
            ui.keyHandler.bindAction(69, false, 'toggleEraser');
        }

        // Deactivate Eraser when Freehand triggers
        var freehandAct = ui.actions.get('insertFreehand');
        if (freehandAct && typeof freehandAct.funct === 'function') {
            var origFreehandFn = freehandAct.funct;
            freehandAct.funct = function() {
                setEraserActive(false);
                return origFreehandFn.apply(this, arguments);
            };
        }

        if (graph.freehand && typeof graph.freehand.startDrawing === 'function') {
            var origStartDrawing = graph.freehand.startDrawing;
            graph.freehand.startDrawing = function() {
                setEraserActive(false);
                return origStartDrawing.apply(this, arguments);
            };
        }

        // Add "Eraser" directly below "Freehand" inside ui.menus.get("insert")
        var insertMenu = ui.menus && ui.menus.get('insert');
        if (insertMenu && typeof insertMenu.funct === 'function') {
            var origInsertMenuFunct = insertMenu.funct;
            insertMenu.funct = function(menu, parent) {
                var origAddMenuItems = ui.menus.addMenuItems;
                ui.menus.addMenuItems = function(m, keys, p) {
                    if (
                        Array.isArray(keys) &&
                        keys.indexOf('insertFreehand') !== -1 &&
                        keys.indexOf('toggleEraser') === -1
                    ) {
                        var idx = keys.indexOf('insertFreehand');
                        keys = keys.slice(0, idx + 1).concat(['toggleEraser'], keys.slice(idx + 1));
                    }
                    return origAddMenuItems.call(this, m, keys, p);
                };
                try {
                    return origInsertMenuFunct.apply(this, arguments);
                } finally {
                    ui.menus.addMenuItems = origAddMenuItems;
                }
            };
        }

        function findFreehandButton(toolbarElt) {
            if (!toolbarElt) return null;
            var buttons = toolbarElt.querySelectorAll('a.geButton');
            for (var i = 0; i < buttons.length; i++) {
                var btn = buttons[i];
                var title = (btn.getAttribute('title') || '').trim();
                if (btn.omniboxAction === 'insertFreehand' || /freehand/i.test(title)) {
                    return btn;
                }
            }
            return null;
        }

        function findInsertGroupFallback(toolbarElt) {
            if (!toolbarElt) return null;
            var buttons = toolbarElt.querySelectorAll('a.geButton');
            var fallbackBtn = null;
            for (var i = 0; i < buttons.length; i++) {
                var btn = buttons[i];
                var title = btn.getAttribute('title') || '';
                if (/insert|connection|waypoint/i.test(title)) {
                    fallbackBtn = btn;
                }
            }
            return fallbackBtn;
        }

        function createToolbarButtonElement() {
            var btn = document.createElement('a');
            btn.className = 'geButton nvlearn-toolbar-eraser';
            btn.setAttribute('title', 'Eraser (E)');
            btn.setAttribute('role', 'button');
            btn.setAttribute('tabindex', '0');
            btn.style.display = 'inline-flex';
            btn.style.alignItems = 'center';
            btn.style.justifyContent = 'center';
            btn.appendChild(createEraserSvg());

            btn.addEventListener('click', function(evt) {
                evt.preventDefault();
                evt.stopPropagation();
                setEraserActive(!eraserActive);
            });
            return btn;
        }

        function mountToolbarEraserButton(attempt) {
            var toolbarElt = ui.toolbar && ui.toolbar.container;
            if (!toolbarElt || toolbarElt.children.length === 0) {
                if (attempt < 20) {
                    setTimeout(function() { mountToolbarEraserButton(attempt + 1); }, 100);
                }
                return;
            }

            var freehandBtn = findFreehandButton(toolbarElt);
            if (!freehandBtn && attempt < 15) {
                setTimeout(function() { mountToolbarEraserButton(attempt + 1); }, 100);
                return;
            }

            if (!eraserBtn) {
                eraserBtn = createToolbarButtonElement();
            }

            if (freehandBtn && freehandBtn.parentNode === toolbarElt) {
                if (freehandBtn.nextSibling !== eraserBtn) {
                    toolbarElt.insertBefore(eraserBtn, freehandBtn.nextSibling);
                }
            } else {
                var groupAnchor = findInsertGroupFallback(toolbarElt);
                if (groupAnchor && groupAnchor.parentNode === toolbarElt) {
                    toolbarElt.insertBefore(eraserBtn, groupAnchor.nextSibling);
                } else if (!eraserBtn.parentNode) {
                    toolbarElt.appendChild(eraserBtn);
                }
            }

            if (!toolbarElt.__nvlearnClickWired) {
                toolbarElt.addEventListener('click', function(evt) {
                    if (!eraserActive) return;
                    var clickedBtn = evt.target && evt.target.closest && evt.target.closest('.geButton');
                    if (clickedBtn && clickedBtn !== eraserBtn) {
                        setEraserActive(false);
                    }
                });
                toolbarElt.__nvlearnClickWired = true;
            }

            syncTheme();
        }

        mountToolbarEraserButton(0);

        if (ui.sidebarContainer) {
            ui.sidebarContainer.addEventListener('mousedown', function() {
                if (eraserActive) setEraserActive(false);
            }, true);
        }

        // Subscribe to Draw.io theme switches & DOM class mutations
        if (ui.editor && typeof ui.editor.addListener === 'function') {
            ui.editor.addListener('darkModeChanged', syncTheme);
        }
        if (typeof ui.addListener === 'function') {
            ui.addListener('darkModeChanged', syncTheme);
        }
        if (typeof MutationObserver !== 'undefined') {
            var themeObserver = new MutationObserver(syncTheme);
            if (document.body) {
                themeObserver.observe(document.body, { attributes: true, attributeFilter: ['class'] });
            }
            if (document.documentElement) {
                themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
            }
        }

        // Vector scrub-to-erase pointer handlers
        var container = graph.container;
        if (container) {
            container.addEventListener('pointerdown', function(evt) {
                if (!eraserActive) return;
                if (evt.pointerType === 'mouse' && evt.button !== 0) return;
                evt.preventDefault();
                evt.stopPropagation();
                isScrubbing = true;
                scrubbedSet = [];
                lastClientPt = { x: evt.clientX, y: evt.clientY };
                collectAlongSegment(evt.clientX, evt.clientY, evt.clientX, evt.clientY);
            }, true);

            container.addEventListener('pointermove', function(evt) {
                if (!eraserActive) return;
                if (isScrubbing) {
                    evt.preventDefault();
                    evt.stopPropagation();
                    if (lastClientPt) {
                        collectAlongSegment(lastClientPt.x, lastClientPt.y, evt.clientX, evt.clientY);
                    } else {
                        collectAlongSegment(evt.clientX, evt.clientY, evt.clientX, evt.clientY);
                    }
                    lastClientPt = { x: evt.clientX, y: evt.clientY };
                } else {
                    var hoverHits = hitTestVectorCells(evt.clientX, evt.clientY);
                    setHoveredCells(hoverHits);
                }
            }, true);

            container.addEventListener('pointerleave', function() {
                if (eraserActive && !isScrubbing) {
                    setHoveredCells([]);
                }
            });

            window.addEventListener('pointerup', function(evt) {
                if (!isScrubbing) return;
                evt.stopPropagation();
                isScrubbing = false;
                lastClientPt = null;
                commitScrubbedDeletion();
            }, true);

            window.addEventListener('pointercancel', function() {
                if (!isScrubbing) return;
                isScrubbing = false;
                lastClientPt = null;
                scrubbedSet = [];
                clearAllHighlights();
            }, true);
        }

        document.addEventListener('keydown', function(evt) {
            if (evt.ctrlKey || evt.metaKey || evt.altKey) return;
            if (isEditableTarget(evt) || graph.isEditing()) return;
            var key = (evt.key || '').toLowerCase();
            if (key === 'escape' && eraserActive) {
                evt.preventDefault();
                setEraserActive(false);
            } else if (key === 'e') {
                evt.preventDefault();
                evt.stopPropagation();
                setEraserActive(!eraserActive);
            }
        }, true);
    }

    if (typeof window.Draw !== 'undefined' && typeof window.Draw.loadPlugin === 'function') {
        window.Draw.loadPlugin(initEraserPlugin);
    }
    if (typeof window.__nvlearnUi !== 'undefined' && window.__nvlearnUi) {
        initEraserPlugin(window.__nvlearnUi);
    }
})();
