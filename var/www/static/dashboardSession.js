const RUNNING_REFRESH_MS = 3000;
const IDLE_REFRESH_MS = 10000;

const sessionPage = document.getElementById('dashboardSession');
const staleNote = document.getElementById('dashboardSessionStale');
const notes = sessionPage.querySelector('.dashboardSessionNotes');
let submissions = 0;

function mergeLiveRegions(freshPage) {
    for (const region of sessionPage.querySelectorAll('[data-live]')) {
        const freshRegion = freshPage.querySelector(`[data-live="${region.dataset.live}"]`);
        const shown = [...region.children];
        const merged = [...freshRegion.children].map((freshChild, index) => {
            const requestId = freshChild.dataset.request;
            if (requestId) {
                return shown.find((child) => child.dataset.request === requestId) || freshChild;
            }
            const shownChild = shown[index];
            return shownChild && shownChild.outerHTML === freshChild.outerHTML ? shownChild : freshChild;
        });
        for (const child of shown) {
            if (!merged.includes(child)) {
                child.remove();
            }
        }
        merged.forEach((child, index) => {
            if (region.children[index] !== child) {
                region.insertBefore(child, region.children[index] || null);
            }
        });
    }
}

async function sessionPageOf(response) {
    const parsed = new DOMParser().parseFromString(await response.text(), 'text/html');
    const freshPage = parsed.getElementById('dashboardSession');
    if (!freshPage) {
        throw new Error('This page can no longer be refreshed — reload it, and log in again if asked.');
    }
    return freshPage;
}

function showStale(problem) {
    staleNote.hidden = !problem;
    staleNote.textContent = problem;
}

function problemText(error) {
    return error instanceof TypeError
        ? 'The dashboard cannot be reached — what you typed is still here.'
        : error.message;
}

async function refresh() {
    const submissionsBefore = submissions;
    if (!document.hidden) {
        try {
            const freshPage = await sessionPageOf(await fetch(window.location.pathname));
            if (submissions === submissionsBefore) {
                mergeLiveRegions(freshPage);
                showStale('');
            }
        } catch (error) {
            showStale(problemText(error));
        }
    }
    scheduleRefresh();
}

function scheduleRefresh() {
    const active = sessionPage.querySelector('.dashboardSessionState.running, .dashboardSessionState.waiting');
    setTimeout(refresh, active ? RUNNING_REFRESH_MS : IDLE_REFRESH_MS);
}

async function submitInPlace(event) {
    event.preventDefault();
    const form = event.target;
    if (form.dataset.sending) {
        return;
    }
    form.dataset.sending = 'true';
    submissions += 1;
    const reply = form.querySelector('#sessionReply');
    const sentText = reply ? reply.value : '';
    try {
        const response = await fetch(form.getAttribute('action'), {
            method: 'POST',
            body: new FormData(form, event.submitter),
        });
        const freshPage = await sessionPageOf(response);
        notes.replaceChildren(...freshPage.querySelector('.dashboardSessionNotes').children);
        mergeLiveRegions(freshPage);
        if (response.ok && reply && reply.value === sentText) {
            reply.value = '';
        }
        showStale('');
        notes.scrollIntoView({ block: 'nearest' });
    } catch (error) {
        showStale(problemText(error));
        staleNote.scrollIntoView({ block: 'nearest' });
    } finally {
        submissions += 1;
        delete form.dataset.sending;
    }
}

sessionPage.addEventListener('submit', submitInPlace);
scheduleRefresh();
