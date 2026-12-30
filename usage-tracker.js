
(function () {
    "use strict";

    let startTime = Date.now();

    const pageMap = {
        "/": "Home",
        "/study-planner": "Education",
        "/daily-planner": "Productivity",
        "/notes": "Education",
        "/quiz": "Quiz",
        "/todo": "Productivity",
        "/goal-tracker": "Productivity",
        "/productivity-manager": "Productivity",
        "/assistant": "AI Assistant",
        "/career-opportunities": "Career",
        "/study-materials": "Study Materials",
        "/calculator": "Tools",
        "/pdf-tools": "Tools",
        "/unit-converter": "Tools",
        "/student-dashboard": "Education"
    };

    const pageName =
        pageMap[window.location.pathname] || "Home";

    function getCSRFToken() {
        const meta = document.querySelector(
            'meta[name="csrf-token"]'
        );

        return meta ? meta.content : "";
    }

    async function saveUsage() {
        const now = Date.now();

        const duration = Math.floor(
            (now - startTime) / 1000
        );

        if (duration < 1) return;

        startTime = now;

        const token = getCSRFToken();

        if (!token) {
            console.warn("Usage not saved: CSRF token missing.");
            return;
        }

        const chunks = [];

        let remaining = duration;

        while (remaining > 0) {
            const seconds = Math.min(remaining, 300);
            chunks.push(seconds);
            remaining -= seconds;
        }

        for (const seconds of chunks) {
            try {
                const response = await fetch(
                    "/api/website-usage",
                    {
                        method: "POST",
                        credentials: "same-origin",
                        headers: {
                            "Content-Type": "application/json",
                            "X-CSRFToken": token
                        },
                        body: JSON.stringify({
                            page_name: pageName,
                            duration_seconds: seconds
                        })
                    }
                );

                if (!response.ok) {
                    console.error(
                        "Usage save failed:",
                        response.status
                    );
                }

            } catch (error) {
                console.error("Usage error:", error);
            }
        }
    }

    setInterval(saveUsage, 60000);

    document.addEventListener(
        "visibilitychange",
        function () {
            if (document.visibilityState === "hidden") {
                saveUsage();
            } else {
                startTime = Date.now();
            }
        }
    );

    window.addEventListener("pagehide", saveUsage);

})();
