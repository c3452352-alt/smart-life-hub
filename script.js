
document.addEventListener("DOMContentLoaded", function () {

    "use strict";

    // ---------------- SEARCH ----------------

    const searchInput = document.getElementById("searchInput");
    const searchButton = document.getElementById("searchButton");

    const cards = document.querySelectorAll(
        ".category-card, .feature-card"
    );

    function searchWebsite() {
        if (!searchInput) return;

        const query = searchInput.value.trim().toLowerCase();

        if (!query) {
            cards.forEach(card => {
                card.style.display = "";
            });
            return;
        }

        let firstMatch = null;

        cards.forEach(card => {
            const content = (card.innerText || "").toLowerCase();
            const matched = content.includes(query);

            card.style.display = matched ? "" : "none";

            if (matched && !firstMatch) {
                firstMatch = card;
            }
        });

        if (firstMatch) {
            firstMatch.scrollIntoView({
                behavior: "smooth",
                block: "center"
            });
        } else {
            alert("No results found!");

            cards.forEach(card => {
                card.style.display = "";
            });
        }
    }

    if (searchButton) {
        searchButton.addEventListener("click", searchWebsite);
    }

    if (searchInput) {
        searchInput.addEventListener("keydown", function (event) {
            if (event.key === "Enter") {
                event.preventDefault();
                searchWebsite();
            }
        });

        searchInput.addEventListener("input", function () {
            if (!this.value.trim()) {
                cards.forEach(card => {
                    card.style.display = "";
                });
            }
        });
    }

    // ---------------- SMOOTH SCROLL ----------------

    document.querySelectorAll('a[href^="#"]').forEach(link => {

        link.addEventListener("click", function (event) {

            const href = this.getAttribute("href");

            if (!href || href === "#") return;

            let target;

            try {
                target = document.querySelector(href);
            } catch (error) {
                console.warn("Invalid link target:", href);
                return;
            }

            if (target) {
                event.preventDefault();

                target.scrollIntoView({
                    behavior: "smooth",
                    block: "start"
                });
            }
        });
    });

    // ---------------- CARD CURSOR ----------------

    cards.forEach(card => {
        if (card.querySelector("a, button")) {
            card.style.cursor = "pointer";
        }
    });

    // ---------------- ERROR CHECK ----------------

    console.log("SmartLife Hub script loaded successfully.");

});
