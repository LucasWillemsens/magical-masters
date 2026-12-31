const sectionLinks = Array.from(document.querySelectorAll('.dashboardSectionLink'));
const overviewModes = Array.from(document.querySelectorAll('.dashboardModeSummary'));
const overviewContainer = document.querySelector('.dashboardOverviewModes');
const overviewGoals = Array.from(document.querySelectorAll('.dashboardModeGoal'));
const overviewSessionLinks = Array.from(document.querySelectorAll('.dashboardModeSession'));
const sections = Array.from(document.querySelectorAll('.dashboardSection'));
let mindmapOpenGoal = null;

function syncOverviewModeHeight() {
    if (overviewContainer === null || overviewModes.length === 0 || overviewContainer.offsetHeight === 0) {
        return;
    }
    const viewportHeight = window.innerHeight
        || (document.documentElement && document.documentElement.clientHeight) || 0;
    let reservedBelowHeight = 0;
    if (typeof getComputedStyle === 'function') {
        const mainElement = document.querySelector('.dashboardMain');
        const overviewElement = document.getElementById('overview');
        if (mainElement !== null && overviewElement !== null) {
            reservedBelowHeight = (parseFloat(getComputedStyle(mainElement).paddingBottom) || 0)
                + (parseFloat(getComputedStyle(overviewElement).marginBottom) || 0);
        }
    }
    const availableHeight = viewportHeight > 0
        ? Math.max(0, viewportHeight - overviewContainer.getBoundingClientRect().top - reservedBelowHeight)
        : 0;
    const previousAlignItems = overviewContainer.style.alignItems || '';
    overviewContainer.style.alignItems = 'flex-start';
    for (const mode of overviewModes) {
        mode.style.height = 'auto';
    }
    const naturalHeights = overviewModes.map((mode) => mode.offsetHeight);
    overviewContainer.style.alignItems = previousAlignItems;
    const shortestNaturalHeight = Math.min(...naturalHeights);
    if (!(shortestNaturalHeight > 0)) {
        for (const mode of overviewModes) {
            mode.style.height = '';
        }
        return;
    }
    const commonHeight = Math.max(availableHeight, shortestNaturalHeight);
    for (const mode of overviewModes) {
        mode.style.height = `${commonHeight}px`;
    }
}

function showSection(sectionId) {
    for (const section of sections) {
        section.classList.toggle('active', section.id === sectionId);
    }
    document.body.classList.toggle('dashboardPlanningBoard', sectionId === 'mindmap');
    if (sectionId === 'overview') {
        syncOverviewModeHeight();
    }
}

function navigateTo(sectionId) {
    showSection(sectionId);
    history.replaceState(null, '', '#' + sectionId);
}

if (sections.length > 0) {
    document.body.classList.add('dashboardTabsEnabled');

    for (const link of sectionLinks) {
        link.addEventListener('click', () => navigateTo(link.dataset.section));
    }

    const OVERVIEW_SWIPE_SLOP_PX = 8;
    const OVERVIEW_SWIPE_CLICK_SUPPRESSION_MS = 1000;
    let overviewSwipe = null;
    let lastOverviewSwipeAt = 0;

    function consumeOverviewSwipeSuppression() {
        if (lastOverviewSwipeAt === 0) {
            return false;
        }
        const suppressed = Date.now() - lastOverviewSwipeAt < OVERVIEW_SWIPE_CLICK_SUPPRESSION_MS;
        lastOverviewSwipeAt = 0;
        return suppressed;
    }

    function overviewSwipeMovedHorizontally(touch) {
        const movedX = touch.clientX - overviewSwipe.startX;
        const movedY = touch.clientY - overviewSwipe.startY;
        return Math.abs(movedX) > OVERVIEW_SWIPE_SLOP_PX && Math.abs(movedX) > Math.abs(movedY);
    }

    function moveOverviewSwipe(event) {
        if (overviewSwipe === null) {
            return;
        }
        const touch = touchWithIdentifier(event.touches, overviewSwipe.identifier);
        if (touch !== null && overviewSwipeMovedHorizontally(touch)) {
            overviewSwipe.swiped = true;
        }
    }

    function endOverviewSwipe(event) {
        if (overviewSwipe !== null) {
            const touch = touchWithIdentifier(event.changedTouches, overviewSwipe.identifier);
            if (touch !== null && overviewSwipeMovedHorizontally(touch)) {
                overviewSwipe.swiped = true;
            }
            if (overviewSwipe.swiped) {
                lastOverviewSwipeAt = Date.now();
            }
        }
        overviewSwipe = null;
        document.removeEventListener('touchmove', moveOverviewSwipe);
        document.removeEventListener('touchend', endOverviewSwipe);
        document.removeEventListener('touchcancel', cancelOverviewSwipe);
    }

    function cancelOverviewSwipe() {
        overviewSwipe = null;
        document.removeEventListener('touchmove', moveOverviewSwipe);
        document.removeEventListener('touchend', endOverviewSwipe);
        document.removeEventListener('touchcancel', cancelOverviewSwipe);
    }

    function startOverviewSwipe(event) {
        if (overviewSwipe !== null) {
            return;
        }
        const touch = event.changedTouches?.[0];
        if (touch === undefined) {
            return;
        }
        lastOverviewSwipeAt = 0;
        overviewSwipe = {
            identifier: touch.identifier,
            startX: touch.clientX,
            startY: touch.clientY,
            swiped: false,
        };
        document.addEventListener('touchmove', moveOverviewSwipe, { passive: true });
        document.addEventListener('touchend', endOverviewSwipe);
        document.addEventListener('touchcancel', cancelOverviewSwipe);
    }

    for (const goal of overviewGoals) {
        goal.addEventListener('click', (event) => {
            event.stopPropagation();
            if (consumeOverviewSwipeSuppression()) {
                return;
            }
            navigateTo('mindmap');
            if (mindmapOpenGoal !== null) {
                mindmapOpenGoal(goal.dataset.goalPath);
            }
        });
        goal.addEventListener('touchstart', startOverviewSwipe, { passive: true });
    }

    for (const sessionLink of overviewSessionLinks) {
        sessionLink.addEventListener('touchstart', startOverviewSwipe, { passive: true });
    }

    if (overviewContainer !== null) {
        overviewContainer.addEventListener('click', (event) => {
            if (consumeOverviewSwipeSuppression()) {
                event.preventDefault();
                event.stopPropagation();
            }
        }, true);
    }

    for (const mode of overviewModes) {
        mode.addEventListener('click', () => {
            if (consumeOverviewSwipeSuppression()) {
                return;
            }
            navigateTo(mode.dataset.section);
        });
        mode.addEventListener('touchstart', startOverviewSwipe, { passive: true });
    }

    const requestedSection = location.hash.slice(1);
    if (sections.some((section) => section.id === requestedSection)) {
        showSection(requestedSection);
    } else {
        showSection(sections[0].id);
    }

    window.addEventListener('resize', syncOverviewModeHeight);
    window.addEventListener('orientationchange', syncOverviewModeHeight);
    if (document.fonts && document.fonts.ready && typeof document.fonts.ready.then === 'function') {
        document.fonts.ready.then(syncOverviewModeHeight);
    }
}

const TOUCH_DRAG_SLOP_PX = 8;
let touchDrag = null;

function touchWithIdentifier(touchList, identifier) {
    return Array.from(touchList ?? []).find((touch) => touch.identifier === identifier) ?? null;
}

function enableTouchOrdering(item, dropTargetsOf, liftDrag, dropHover, endDrag) {
    item.addEventListener('touchstart', (event) => {
        if (touchDrag !== null || !item.draggable) {
            return;
        }
        const touch = event.changedTouches?.[0];
        if (touch === undefined) {
            return;
        }
        touchDrag = {
            item,
            identifier: touch.identifier,
            startX: touch.clientX,
            startY: touch.clientY,
            clientX: touch.clientX,
            clientY: touch.clientY,
            lifted: false,
            dropTargetsOf,
            liftDrag,
            dropHover,
            endDrag,
        };
        document.addEventListener('touchmove', moveTouchOrdering, { passive: false });
        document.addEventListener('touchend', endTouchOrdering);
        document.addEventListener('touchcancel', cancelTouchOrdering);
    }, { passive: true });
}

function clearTouchOrdering() {
    touchDrag = null;
    document.removeEventListener('touchmove', moveTouchOrdering);
    document.removeEventListener('touchend', endTouchOrdering);
    document.removeEventListener('touchcancel', cancelTouchOrdering);
}

function touchDropTarget(drag) {
    for (const target of drag.dropTargetsOf()) {
        if (target === drag.item || target.hidden) {
            continue;
        }
        const targetBox = target.getBoundingClientRect();
        if (drag.clientX >= targetBox.left && drag.clientX <= targetBox.right
                && drag.clientY >= targetBox.top && drag.clientY <= targetBox.bottom) {
            return target;
        }
    }
    return null;
}

function moveTouchOrdering(event) {
    const drag = touchDrag;
    const touch = drag === null ? null : touchWithIdentifier(event.touches, drag.identifier);
    if (touch === null) {
        return;
    }
    drag.clientX = touch.clientX;
    drag.clientY = touch.clientY;
    if (!drag.lifted) {
        const dx = touch.clientX - drag.startX;
        const dy = touch.clientY - drag.startY;
        if (Math.max(Math.abs(dx), Math.abs(dy)) < TOUCH_DRAG_SLOP_PX) {
            return;
        }
        drag.lifted = true;
        drag.liftDrag();
    }
    if (event.cancelable === false) {
        clearTouchOrdering();
        drag.endDrag(false);
        return;
    }
    event.preventDefault();
    const hovered = touchDropTarget(drag);
    if (hovered !== null) {
        drag.dropHover(hovered, drag.clientY);
    }
}

function endTouchOrdering(event) {
    const drag = touchDrag;
    const touch = drag === null ? null : touchWithIdentifier(event.changedTouches, drag.identifier);
    if (touch === null) {
        return;
    }
    if (!drag.lifted) {
        clearTouchOrdering();
        return;
    }
    event.preventDefault();
    drag.clientX = touch.clientX;
    drag.clientY = touch.clientY;
    const hovered = touchDropTarget(drag);
    if (hovered !== null) {
        drag.dropHover(hovered, drag.clientY);
    }
    drag.endDrag(true);
    clearTouchOrdering();
}

function cancelTouchOrdering() {
    const drag = touchDrag;
    if (drag === null) {
        return;
    }
    clearTouchOrdering();
    if (drag.lifted) {
        drag.endDrag(false);
    }
}

const priorityForms = Array.from(document.querySelectorAll('.dashboardPriorityForm'));

for (const form of priorityForms) {
    const toggle = form.querySelector('.dashboardPriorityToggle');
    toggle.addEventListener('change', () => {
        form.querySelector('input[name="mark"]').value = toggle.checked ? 'true' : 'false';
        form.submit();
    });
}

const confirmForms = Array.from(document.querySelectorAll('.dashboardConfirmForm'));

for (const form of confirmForms) {
    const confirmToggle = form.querySelector('input[name="confirm"]');
    const confirmButton = form.querySelector('button[type="submit"]');
    if (confirmToggle === null || confirmButton === null) {
        continue;
    }
    const blockedTitle = confirmButton.getAttribute('title') || 'Check the confirmation first.';
    const syncConfirmButton = () => {
        confirmButton.disabled = !confirmToggle.checked;
        confirmButton.setAttribute('title', confirmToggle.checked ? '' : blockedTitle);
    };
    confirmToggle.addEventListener('change', syncConfirmButton);
    syncConfirmButton();
}

const gameIncluded = document.querySelector('.dashboardPublishForm input[name="repository"][value="game"]');

if (gameIncluded !== null) {
    const destinations = Array.from(document.querySelectorAll('.dashboardGameDestination'));
    const syncDestinations = () => {
        for (const destination of destinations) {
            destination.querySelector('input').disabled = !gameIncluded.checked;
            destination.title = gameIncluded.checked ? '' : 'Include the game repository first.';
        }
    };
    gameIncluded.addEventListener('change', syncDestinations);
    syncDestinations();
}

const memoryCriticForm = document.querySelector('.dashboardMemoryCriticForm');
const memoryCriticAsk = document.querySelector('.dashboardMemoryCriticAsk');

if (memoryCriticForm !== null && memoryCriticAsk !== null) {
    const selectedMemoryPaths = new Set();
    const memoryCriticPaths = memoryCriticForm.querySelector('input[name="paths"]');

    function syncMemoryCriticAsk() {
        const count = selectedMemoryPaths.size;
        memoryCriticAsk.textContent = count === 0
            ? 'Ask the critic about all memory files'
            : `Ask the critic about the ${count} selected ${count === 1 ? 'file' : 'files'}`;
        memoryCriticAsk.setAttribute('title', count === 0
            ? 'Hand every memory file to the critic agent; select files to review only those.'
            : `Hand only the selected ${count === 1 ? 'file' : 'files'} to the critic agent; clear the selection to review all.`);
        memoryCriticPaths.value = count === 0
            ? memoryCriticPaths.dataset.allPaths
            : Array.from(selectedMemoryPaths).sort().join(',');
    }

    for (const select of document.querySelectorAll('.dashboardMemorySelect')) {
        select.addEventListener('change', () => {
            if (select.checked) {
                selectedMemoryPaths.add(select.dataset.path);
            } else {
                selectedMemoryPaths.delete(select.dataset.path);
            }
            syncMemoryCriticAsk();
        });
        if (select.checked) {
            selectedMemoryPaths.add(select.dataset.path);
        }
    }

    syncMemoryCriticAsk();
}

const candidateSelects = Array.from(document.querySelectorAll('.dashboardCandidateSelect'));
const candidateDecisions = Array.from(
    document.querySelectorAll('.dashboardCandidateAcceptForm, .dashboardCandidateDenyForm'),
).map((form) => {
    const button = form.querySelector('button[type="submit"]');
    return {
        form,
        button,
        label: button.textContent,
        blockedTitle: button.getAttribute('title'),
        readyTitle: form.classList.contains('dashboardCandidateAcceptForm')
            ? 'Writes each selected candidate as a new rule at the strictness of its position, then removes it from the candidates.'
            : 'Removes each selected candidate and records each withdrawal as a lesson. The candidates stay in the git history.',
    };
});

function syncCandidateDecisions() {
    const selection = candidateSelects.filter((select) => select.checked);
    for (const { form, button, label, blockedTitle, readyTitle } of candidateDecisions) {
        form.querySelector('input[name="selection"]').value = selection.map((select) => select.value).join('\n');
        button.disabled = selection.length === 0;
        button.textContent = selection.length === 0 ? label : `${label} (${selection.length})`;
        button.setAttribute('title', selection.length === 0 ? blockedTitle : readyTitle);
    }
}

for (const select of candidateSelects) {
    select.addEventListener('change', syncCandidateDecisions);
}

function fillPathBreadcrumbs(breadcrumbs, path) {
    breadcrumbs.textContent = '';
    path.split('/').forEach((segment, depth) => {
        if (depth > 0) {
            const separator = document.createElement('span');
            separator.className = 'dashboardBreadcrumbSeparator';
            separator.textContent = '›';
            breadcrumbs.appendChild(separator);
        }
        const label = document.createElement('span');
        label.className = 'dashboardBreadcrumb';
        label.textContent = segment;
        breadcrumbs.appendChild(label);
    });
}

const entryDetailsScript = document.getElementById('dashboardEntryDetails');
const entryDetails = entryDetailsScript !== null ? JSON.parse(entryDetailsScript.textContent) : {};
const savedEntryPath = new URLSearchParams(location.search).get('saved') || '';

for (const entryLayout of document.querySelectorAll('.dashboardEntryLayout')) {
    const entryRows = Array.from(entryLayout.querySelectorAll('.dashboardEntryRow'));
    const entryPane = entryLayout.querySelector('.dashboardGoalDetail');
    const entryForms = {
        file: entryPane.querySelector('.dashboardFileForm'),
        candidate: entryPane.querySelector('.dashboardCandidateEditForm'),
        idea: entryPane.querySelector('.dashboardIdeaEditForm'),
    };

    function openEntry(row) {
        const detail = entryDetails[row.dataset.entry];
        for (const other of entryRows) {
            other.classList.toggle('dashboardEntryPicked', other === row);
        }
        entryPane.querySelector('.dashboardGoalDetailPlaceholder').hidden = true;
        entryPane.querySelector('.dashboardGoalDetailBody').hidden = false;
        fillPathBreadcrumbs(entryPane.querySelector('.dashboardBreadcrumbs'), detail.path);
        entryPane.querySelector('.dashboardGoalDetailName').textContent = detail.name;
        for (const [kind, form] of Object.entries(entryForms)) {
            if (form !== null) {
                form.hidden = kind !== detail.kind;
            }
        }
        const form = entryForms[detail.kind];
        if (detail.kind === 'file') {
            form.querySelector('input[name="path"]').value = detail.path;
            form.querySelector('textarea[name="content"]').value = detail.content;
        } else if (detail.kind === 'candidate') {
            form.querySelector('input[name="path"]').value = detail.path;
            form.querySelector('input[name="candidate"]').value = detail.name;
            form.querySelector('textarea[name="text"]').value = detail.text;
        } else {
            form.querySelector('input[name="idea"]').value = detail.name;
            form.querySelector('input[name="title"]').value = detail.name;
            form.querySelector('textarea[name="prose"]').value = detail.prose;
            const ideaContext = form.querySelector('.dashboardIdeaContext');
            ideaContext.textContent = detail.context;
            ideaContext.hidden = detail.context === '';
        }
    }

    for (const row of entryRows) {
        row.addEventListener('click', (event) => {
            if (event.target.closest('form, input, a') === null) {
                openEntry(row);
            }
        });
        if (row.dataset.entry === savedEntryPath) {
            openEntry(row);
        }
    }
}

function enableOrdering(list, saveOrder) {
    const rows = Array.from(list.children);
    const nodeOf = (row) => row.querySelector('.dashboardOrderNode');
    let draggedRow = null;

    function reorder(row, clientY) {
        if (draggedRow === null || draggedRow === row) {
            return false;
        }
        const rowBox = row.getBoundingClientRect();
        const reference = clientY < rowBox.top + rowBox.height / 2 ? row : row.nextSibling;
        if (reference !== draggedRow && reference.previousElementSibling !== draggedRow) {
            list.insertBefore(draggedRow, reference);
        }
        return true;
    }

    function endDrag(row, completed) {
        if (draggedRow !== row) {
            return;
        }
        draggedRow = null;
        if (completed) {
            saveOrder(Array.from(list.children));
        }
    }

    for (const row of rows) {
        const node = nodeOf(row);
        node.addEventListener('dragstart', (event) => {
            draggedRow = row;
            event.dataTransfer.setData('text/plain', row.dataset.orderKey);
            event.dataTransfer.effectAllowed = 'move';
        });
        node.addEventListener('dragover', (event) => {
            if (reorder(row, event.clientY)) {
                event.preventDefault();
                event.dataTransfer.dropEffect = 'move';
            }
        });
        node.addEventListener('dragend', () => endDrag(row, true));
        enableTouchOrdering(
            node,
            () => rows.map(nodeOf),
            () => {
                draggedRow = row;
            },
            (hovered, clientY) => reorder(hovered.parentNode, clientY),
            (completed) => endDrag(row, completed),
        );
    }
}

for (const list of document.querySelectorAll('.dashboardOrderList')) {
    const loadedOrder = Array.from(list.children).map((row) => row.dataset.orderKey);
    const form = document.querySelector(`.${list.dataset.orderForm}`);
    enableOrdering(list, (rows) => {
        const order = rows.map((row) => row.dataset.orderKey);
        if (order.join('\n') === loadedOrder.join('\n')) {
            return;
        }
        form.querySelector('input[name="order"]').value = order.join('\n');
        form.submit();
    });
}

const mindmap = document.getElementById('dashboardMindmap');

if (mindmap) {
    const mindmapNodes = [];
    const nodeByPath = new Map();
    const nodeParents = new Map();
    const nodeChildren = new Map();
    const nodeDepths = new Map();

    function collectMindmapNodes(container, parentPath) {
        for (const element of container.children) {
            if (!element.classList.contains('dashboardMindmapNode')) {
                continue;
            }
            const path = element.dataset.path;
            mindmapNodes.push(element);
            nodeByPath.set(path, element);
            nodeParents.set(path, parentPath);
            nodeChildren.set(path, []);
            if (parentPath !== null) {
                nodeChildren.get(parentPath).push(element);
            }
            const childrenContainer = element.querySelector(':scope > .dashboardMindmapChildren');
            if (childrenContainer !== null) {
                collectMindmapNodes(childrenContainer, path);
            }
        }
    }
    collectMindmapNodes(mindmap, null);
    for (const node of mindmapNodes) {
        const parent = nodeParents.get(node.dataset.path);
        nodeDepths.set(node.dataset.path, parent === null ? 1 : nodeDepths.get(parent) + 1);
        mindmap.appendChild(node);
    }
    const maxDepth = mindmapNodes.reduce(
        (deepest, node) => Math.max(deepest, nodeDepths.get(node.dataset.path)), 0);
    const levelSelect = document.getElementById('dashboardMindmapLevelSelect');
    const breadcrumb = document.getElementById('dashboardMindmapBreadcrumb');
    const newGoalForm = document.querySelector('.dashboardMindmapNewGoalForm');
    const newGoalButton = newGoalForm.querySelector('.dashboardMindmapNewGoal');
    const deleteForm = document.querySelector('.dashboardMindmapDeleteForm');
    const deleteButton = document.querySelector('.dashboardMindmapDelete');
    const pageParams = new URLSearchParams(location.search);
    let selectedLevel = 1;
    let focusPath = null;
    const postedLevel = parseInt(pageParams.get('level') || '1', 10);
    if (postedLevel >= 1 && postedLevel <= maxDepth) {
        selectedLevel = postedLevel;
    }
    const postedFocus = pageParams.get('focus') || '';
    if (postedFocus !== '' && nodeByPath.has(postedFocus)) {
        focusPath = postedFocus;
    }

    mindmapOpenGoal = openGoalDetail;

    function shownNodes() {
        if (focusPath !== null) {
            return nodeChildren.get(focusPath);
        }
        return mindmapNodes.filter((node) => nodeDepths.get(node.dataset.path) === selectedLevel);
    }

    function renderMindmap() {
        const shownPaths = new Set(shownNodes().map((node) => node.dataset.path));
        for (const node of mindmapNodes) {
            node.hidden = !shownPaths.has(node.dataset.path);
        }
        levelSelect.value = String(focusPath !== null ? nodeDepths.get(focusPath) + 1 : selectedLevel);
        for (const form of document.querySelectorAll('.dashboardMindmapForm, .dashboardMindmapDeleteForm')) {
            form.querySelector('input[name="level"]').value = String(selectedLevel);
            form.querySelector('input[name="focus"]').value = focusPath || '';
        }
        renderBreadcrumb();
        syncNewGoalControl();
        syncGoalSelection();
    }

    function showLevel(level) {
        selectedLevel = Math.min(Math.max(level, 1), Math.max(maxDepth, 1));
        focusPath = null;
        renderMindmap();
    }

    function drillInto(path) {
        focusPath = path;
        renderMindmap();
    }

    function renderBreadcrumb() {
        breadcrumb.textContent = '';
        if (focusPath === null) {
            return;
        }
        const shownLevel = nodeDepths.get(focusPath) + 1;
        const backToLevel = document.createElement('button');
        backToLevel.type = 'button';
        backToLevel.className = 'dashboardBreadcrumb dashboardBreadcrumbJump';
        backToLevel.textContent = `‹ Level ${shownLevel}`;
        backToLevel.title = `Back to every level-${shownLevel} goal`;
        backToLevel.addEventListener('click', () => showLevel(shownLevel));
        breadcrumb.appendChild(backToLevel);
        const chain = [];
        for (let walker = focusPath; walker !== null; walker = nodeParents.get(walker)) {
            chain.unshift(walker);
        }
        for (const segmentPath of chain) {
            const separator = document.createElement('span');
            separator.className = 'dashboardBreadcrumbSeparator';
            separator.textContent = '›';
            breadcrumb.appendChild(separator);
            if (segmentPath === focusPath) {
                const label = document.createElement('span');
                label.className = 'dashboardBreadcrumb';
                label.textContent = segmentPath.split('/').pop();
                breadcrumb.appendChild(label);
            } else {
                const jump = document.createElement('button');
                jump.type = 'button';
                jump.className = 'dashboardBreadcrumb dashboardBreadcrumbJump';
                jump.textContent = segmentPath.split('/').pop();
                jump.addEventListener('click', () => drillInto(segmentPath));
                breadcrumb.appendChild(jump);
            }
        }
    }

    function syncNewGoalControl() {
        const parentInput = newGoalForm.querySelector('input[name="parent"]');
        if (focusPath !== null) {
            parentInput.value = focusPath;
            newGoalButton.disabled = false;
            newGoalButton.setAttribute('title',
                `Create a new goal beneath ${focusPath.split('/').pop()}`);
        } else if (selectedLevel === 1) {
            parentInput.value = 'roadmap';
            newGoalButton.disabled = false;
            newGoalButton.setAttribute('title', 'Create a new roadmap area');
        } else {
            newGoalButton.disabled = true;
            newGoalButton.setAttribute('title', 'Drill into a goal to create one beneath it.');
        }
    }

    levelSelect.addEventListener('change', () => showLevel(parseInt(levelSelect.value, 10)));

    for (const deeper of mindmap.querySelectorAll('.dashboardMindmapDeeper')) {
        deeper.addEventListener('click', (event) => {
            event.stopPropagation();
            drillInto(deeper.dataset.path);
        });
    }

    let draggedGoal = null;
    let lastGoalDragAt = 0;

    for (const node of mindmapNodes) {
        node.addEventListener('dragstart', (event) => {
            draggedGoal = node;
            event.dataTransfer.setData('text/plain', node.dataset.path);
            event.dataTransfer.effectAllowed = 'move';
        });
        node.addEventListener('dragover', (event) => {
            if (reorderDraggedGoal(node, event.clientY)) {
                event.preventDefault();
                event.dataTransfer.dropEffect = 'move';
            }
        });
        node.addEventListener('dragend', () => endDraggedGoal(node, true));
        node.addEventListener('click', () => {
            if (Date.now() - lastGoalDragAt < 400) {
                return;
            }
            openGoalDetail(node.dataset.path);
        });
        enableTouchOrdering(node, () => mindmapNodes, () => {
            draggedGoal = node;
        }, reorderDraggedGoal, (completed) => endDraggedGoal(node, completed));
    }

    function reorderDraggedGoal(node, clientY) {
        if (draggedGoal === null || draggedGoal === node || !node.draggable
                || nodeParents.get(node.dataset.path) !== nodeParents.get(draggedGoal.dataset.path)) {
            return false;
        }
        const nodeBox = node.getBoundingClientRect();
        const dropAbove = clientY < nodeBox.top + nodeBox.height / 2;
        const reference = dropAbove ? node : node.nextSibling;
        if (reference === draggedGoal || reference.previousElementSibling === draggedGoal) {
            return true;
        }
        const parentPath = nodeParents.get(draggedGoal.dataset.path);
        mindmap.insertBefore(draggedGoal, reference);
        nodeChildren.set(parentPath, nodesUnderParent(parentPath));
        return true;
    }

    function endDraggedGoal(node, completed) {
        if (draggedGoal !== node) {
            return;
        }
        draggedGoal = null;
        if (!completed) {
            return;
        }
        lastGoalDragAt = Date.now();
        saveDraggedGoalOrder(node);
    }

    function nodesUnderParent(parentPath) {
        return Array.from(mindmap.children).filter((element) =>
            element.classList.contains('dashboardMindmapNode')
            && nodeParents.get(element.dataset.path) === parentPath);
    }

    function saveDraggedGoalOrder(dragged) {
        const parentPath = nodeParents.get(dragged.dataset.path);
        const loadedOrder = mindmapNodes
            .filter((node) => node.draggable && nodeParents.get(node.dataset.path) === parentPath)
            .map((node) => node.dataset.path);
        const draggedOrder = nodesUnderParent(parentPath)
            .filter((element) => element.draggable)
            .map((element) => element.dataset.path);
        if (draggedOrder.join('|') === loadedOrder.join('|')) {
            return;
        }
        const form = document.querySelector('.dashboardMindmapForm');
        form.querySelector('input[name="path"]').value = dragged.dataset.orderPath;
        form.querySelector('input[name="order"]').value = draggedOrder
            .map((path) => path.split('/').pop())
            .join(',');
        form.submit();
    }

    const selectedGoalPaths = new Set();

    function syncGoalSelection() {
        for (const node of mindmapNodes) {
            const select = node.querySelector('.dashboardMindmapSelect');
            if (select === null) {
                continue;
            }
            const selected = selectedGoalPaths.has(node.dataset.path);
            select.checked = selected;
            node.classList.toggle('dashboardMindmapSelected', selected);
        }
        const count = selectedGoalPaths.size;
        deleteButton.disabled = count === 0;
        deleteButton.textContent = count === 0 ? 'Delete selected' : `Delete selected (${count})`;
        if (count === 0) {
            deleteButton.setAttribute('title', 'Select at least one goal to delete.');
        } else {
            deleteButton.setAttribute('title',
                `Removes the ${count === 1 ? 'goal' : 'goals'} and every file beneath, subgoals included.`);
        }
    }

    for (const select of mindmap.querySelectorAll('.dashboardMindmapSelect')) {
        select.addEventListener('click', (event) => {
            event.stopPropagation();
            if (selectedGoalPaths.has(select.dataset.path)) {
                selectedGoalPaths.delete(select.dataset.path);
            } else {
                selectedGoalPaths.add(select.dataset.path);
            }
            syncGoalSelection();
        });
    }

    deleteButton.addEventListener('click', () => {
        if (selectedGoalPaths.size === 0) {
            return;
        }
        deleteForm.querySelector('input[name="paths"]').value =
            Array.from(selectedGoalPaths).sort().join(',');
        deleteForm.submit();
    });

    renderMindmap();

    const goalDetailsScript = document.getElementById('dashboardMindmapDetails');
    const goalDetails = goalDetailsScript !== null
        ? JSON.parse(goalDetailsScript.textContent)
        : {};
    const goalDetail = document.getElementById('dashboardGoalDetail');

    function openGoalDetail(path) {
        const detail = goalDetails[path];
        if (detail === undefined) {
            return;
        }
        const node = nodeByPath.get(path);
        if (node !== undefined && node.hidden) {
            const parentPath = nodeParents.get(path);
            if (parentPath === null) {
                showLevel(1);
            } else {
                drillInto(parentPath);
            }
        }
        for (const other of mindmapNodes) {
            other.classList.toggle('dashboardMindmapOpen', other.dataset.path === path);
        }
        goalDetail.querySelector('.dashboardGoalDetailPlaceholder').hidden = true;
        const body = goalDetail.querySelector('.dashboardGoalDetailBody');
        body.hidden = false;
        fillGoalBreadcrumbs(path);
        goalDetail.querySelector('.dashboardGoalDetailName').textContent = detail.name;
        const state = goalDetail.querySelector('.dashboardGoalDetailState');
        state.hidden = detail.state === 'planned';
        state.textContent = detail.state === 'done' ? 'Completed' : 'In progress';
        const missing = goalDetail.querySelector('.dashboardGoalDetailMissing');
        const editForm = goalDetail.querySelector('.dashboardFileForm');
        missing.hidden = detail.descriptionPath !== null;
        editForm.hidden = detail.descriptionPath === null;
        editForm.querySelector('input[name="path"]').value = detail.descriptionPath;
        editForm.querySelector('textarea[name="content"]').value = detail.content;
        const sessionsBlock = goalDetail.querySelector('.dashboardGoalSessions');
        const sessionsList = goalDetail.querySelector('.dashboardGoalSessionList');
        sessionsList.textContent = '';
        const sessions = detail.sessions || [];
        sessionsBlock.hidden = sessions.length === 0;
        for (const session of sessions) {
            const item = document.createElement('li');
            const link = document.createElement('a');
            link.setAttribute('href', session.url);
            link.textContent = session.title;
            const time = document.createElement('span');
            time.className = 'dashboardGoalSessionTime';
            time.textContent = session.time;
            item.appendChild(link);
            item.appendChild(time);
            sessionsList.appendChild(item);
        }
        if (node !== undefined) {
            node.scrollIntoView({ block: 'center' });
        }
    }

    function fillGoalBreadcrumbs(path) {
        const breadcrumbs = goalDetail.querySelector('.dashboardBreadcrumbs');
        breadcrumbs.textContent = '';
        const segments = path.split('/');
        for (let depth = 0; depth < segments.length; depth += 1) {
            if (depth > 0) {
                const separator = document.createElement('span');
                separator.className = 'dashboardBreadcrumbSeparator';
                separator.textContent = '›';
                breadcrumbs.appendChild(separator);
            }
            const segmentPath = segments.slice(0, depth + 1).join('/');
            const subgoalNodes = nodeChildren.get(segmentPath);
            if (subgoalNodes === undefined) {
                const label = document.createElement('span');
                label.className = 'dashboardBreadcrumb';
                label.textContent = segments[depth];
                breadcrumbs.appendChild(label);
                continue;
            }
            const jump = document.createElement('button');
            jump.type = 'button';
            jump.textContent = segments[depth];
            if (subgoalNodes.length === 0) {
                jump.className = 'dashboardBreadcrumb dashboardBreadcrumbBlocked';
                jump.disabled = true;
                jump.setAttribute('title', `${segments[depth]} has no subgoals to show.`);
            } else {
                jump.className = 'dashboardBreadcrumb dashboardBreadcrumbJump';
                jump.setAttribute('title', `Show ${segments[depth]}'s subgoals`);
                jump.addEventListener('click', () => drillInto(segmentPath));
            }
            breadcrumbs.appendChild(jump);
        }
    }

    const savedDescriptionPath = pageParams.get('saved') || '';
    if (savedDescriptionPath !== '') {
        for (const [path, detail] of Object.entries(goalDetails)) {
            if (detail.descriptionPath === savedDescriptionPath) {
                openGoalDetail(path);
                break;
            }
        }
    }
}
