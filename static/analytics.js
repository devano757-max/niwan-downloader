(function () {
  "use strict";

  var ID = "G-2M8NR19F2W";
  var KEY = "niwan_analytics_consent_v1";

  var panel = document.getElementById("privacy-consent");
  var acceptButton = document.getElementById("privacy-consent-accept");
  var rejectButton = document.getElementById("privacy-consent-reject");
  var settingsLink = document.getElementById("privacy-settings-link");
  var loaded = false;

  if (!panel || !acceptButton || !rejectButton) return;

  function loadAnalytics() {
    window["ga-disable-" + ID] = false;
    if (loaded) return;
    loaded = true;
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () {
      window.dataLayer.push(arguments);
    };

    window.gtag("js", new Date());
    window.gtag("config", ID);

    var script = document.createElement("script");
    script.async = true;
    script.src = "https://www.googletagmanager.com/gtag/js?id=" + ID;
    document.head.appendChild(script);
  }

  function clearAnalyticsCookies() {
    document.cookie.split(";").forEach(function (item) {
      var name = item.split("=")[0].trim();

      if (name === "_ga" || name.indexOf("_ga_") === 0) {
        ["", location.hostname, "." + location.hostname].forEach(function (domain) {
          var cookie = name + "=; Max-Age=0; path=/; SameSite=Lax";
          if (domain) cookie += "; domain=" + domain;
          document.cookie = cookie;
        });
      }
    });
  }

  function saveChoice(choice) {
    try {
      localStorage.setItem(KEY, choice);
    } catch (error) {
      // Pilihan tetap berlaku selama halaman ini terbuka.
    }

    if (choice === "accepted") {
      loadAnalytics();
    } else {
      window["ga-disable-" + ID] = true;
      clearAnalyticsCookies();
    }

    panel.hidden = true;
  }

  acceptButton.addEventListener("click", function () {
    saveChoice("accepted");
  });

  rejectButton.addEventListener("click", function () {
    saveChoice("rejected");
  });

  if (settingsLink) {
    settingsLink.addEventListener("click", function (event) {
      event.preventDefault();
      panel.hidden = false;
      panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  }

  var choice = null;

  try {
    choice = localStorage.getItem(KEY);
  } catch (error) {
    choice = null;
  }

  if (choice === "accepted") {
    loadAnalytics();
  } else if (choice === "rejected") {
    window["ga-disable-" + ID] = true;
    clearAnalyticsCookies();
    panel.hidden = true;
  } else {
    window["ga-disable-" + ID] = true;
    clearAnalyticsCookies();
    panel.hidden = false;
  }
})();
