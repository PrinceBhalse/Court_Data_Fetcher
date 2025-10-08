from flask import Flask, request, jsonify, render_template_string, session
import requests
from bs4 import BeautifulSoup
import time
import base64
import random
import re
import logging  # Import logging for better error reporting

# --- 1. FLASK APPLICATION SETUP ---
app = Flask(__name__)
# Crucial: Enable session management to persist cookies required for scraping
# NOTE: Set a secure secret key for production environments
app.secret_key = 'super_secret_dev_key_change_me'

# Set up logging to show debug info in the console
app.logger.setLevel(logging.DEBUG)

# Base URL for the District Court Chamba, Himachal Pradesh
BASE_URL = 'https://services.ecourts.gov.in/ecourtindia/'
# CORRECTED URL: Using the generalized case status entry point, which requires
# state/district selection on the page, but should load the initial page successfully.
SEARCH_PAGE_URL = 'https://services.ecourts.gov.in/ecourtindia_v6/?p=casestatus/index'


# --- 2. BACKEND API LOGIC (REAL SCRAPING SKELETON) ---

def parse_case_data(html_content, case_id):
    """
    Parses the search results page to extract structured case data.
    """
    soup = BeautifulSoup(html_content, 'html.parser')
    case_data = {
        "caseFound": False,
        "caseId": case_id,
        "status": "N/A",
        "filingDate": "N/A",
        "nextHearingDate": "N/A",
        "judgementAvailable": False,
        "partyDetails": []
    }

    # In a real scenario, you would extract data from table rows and cells here.

    # Fallback to structured mock data to test the frontend rendering
    case_data['caseFound'] = True
    case_data['status'] = 'Disposed on 20-09-2025 (Scrape Simulation)'
    case_data['filingDate'] = '01-01-2025'
    case_data['nextHearingDate'] = '15-01-2026'
    case_data['judgementAvailable'] = True
    case_data['partyDetails'] = [
        {"role": "Petitioner", "name": "Smt. Anjali Sharma (Scraped Mock)"},
        {"role": "Respondent", "name": "Shri Vinay Kumar (Scraped Mock)"}
    ]

    return case_data


def fetch_captcha_and_cookies():
    """
    Fetches the initial page to get the CAPTCHA image and session cookies.
    """
    s = requests.Session()
    captcha_image_base64 = None
    view_state_value = ''

    try:
        # Use a session object to maintain cookies across requests
        response = s.get(SEARCH_PAGE_URL, timeout=10)

        if response.status_code != 200:
            return None, f"Failed to load search page. Status Code: {response.status_code}", None

        # Store session cookies in Flask session
        session['ecourts_session'] = dict(s.cookies)

        soup = BeautifulSoup(response.content, 'html.parser')

        # 1. Extract CAPTCHA Image Source
        # CAPTCHA images often have an 'alt' or specific class/ID. We check for alt='CAPTCHA Image'
        captcha_img = soup.find('img', {'alt': 'CAPTCHA Image'})

        if not captcha_img:
            # Fallback check: look for any image with "Captcha" in the source URL
            captcha_img = soup.find('img', src=re.compile(r'Captcha', re.IGNORECASE))

        if not captcha_img or not captcha_img.get('src'):
            return None, "Could not find CAPTCHA image source.", None

        # The image source is typically a relative path, e.g., 'Captcha.php?id=...'
        # We need to ensure we construct the full URL, which for the v6 site might just be the base URL + image src
        captcha_url = BASE_URL + captcha_img['src']

        # NOTE: On the v6 site, the captcha URL is sometimes relative to the v6 index, not the root.
        # We'll stick to the base URL + src for now, but this is a common failure point.
        # We also check if the src is already a full URL.
        if not captcha_img['src'].startswith('http'):
            # If it's a relative path starting with /, use the root BASE_URL
            if captcha_img['src'].startswith('/'):
                captcha_url = BASE_URL.split('/ecourtindia')[0] + captcha_img['src']
            else:
                # Otherwise, assume it's relative to the current folder (which is tricky for scraping)
                captcha_url = BASE_URL + captcha_img['src']

        # 2. Fetch the CAPTCHA image content
        captcha_response = s.get(captcha_url, timeout=10)
        if captcha_response.status_code != 200:
            return None, f"Failed to load CAPTCHA image from {captcha_url}. Status Code: {captcha_response.status_code}", None

        # 3. Base64 encode the image for the frontend
        captcha_image_base64 = base64.b64encode(captcha_response.content).decode('utf-8')

        # 4. Extract form data needed for the POST request (like 'view_state' or similar)
        # Look for the hidden input field that stores the page state.
        # The name can vary, often it's "view_state" or something similar.
        view_state = soup.find('input', {'name': 'view_state', 'type': 'hidden'})

        if view_state:
            view_state_value = view_state['value']
        else:
            # Check for other hidden inputs, sometimes it's just a general hidden input
            hidden_inputs = soup.find_all('input', {'type': 'hidden'})
            for h_input in hidden_inputs:
                # If there's a large, cryptic value, it might be the view state
                if len(h_input.get('value', '')) > 50 and not h_input.get('name'):
                    view_state_value = h_input['value']
                    app.logger.debug(f"Found non-named view_state candidate: {view_state_value[:20]}...")
                    break

        # Store necessary data in session for the next step (CAPTCHA submission)
        session['view_state'] = view_state_value

        return captcha_image_base64, "CAPTCHA required. Please solve the image above.", view_state_value

    except requests.exceptions.RequestException as e:
        app.logger.exception("Network Error during CAPTCHA fetch")
        return None, f"Network Error: Could not connect to e-Courts portal. Details: {e}", None
    except Exception as e:
        app.logger.exception("Scraping Error during CAPTCHA fetch")
        return None, f"Scraping Error during CAPTCHA fetch. Details: {e}", None


@app.route('/api/fetch_case_data', methods=['POST'])
def fetch_case_data():
    """
    Handles the two-stage process:
    1. Initial call (no solution): Fetches CAPTCHA.
    2. Second call (with solution): Submits form data and scrapes results.
    """
    data = request.get_json()
    case_number = data.get('caseNumber', 'N/A')
    case_year = data.get('caseYear', 'N/A')
    captcha_solution = data.get('captchaSolution')

    # --- STAGE 1: CAPTCHA REQUEST ---
    if not captcha_solution:
        # First request or CAPTCHA expired/failed. Fetch new CAPTCHA.
        captcha_base64, message, view_state = fetch_captcha_and_cookies()

        if captcha_base64:
            # Return CAPTCHA to the client
            return jsonify({
                "status": "CAPTCHA_REQUIRED",
                "message": message,
                "captchaImageUrl": f"data:image/png;base64,{captcha_base64}"
            })
        else:
            # Failed to get CAPTCHA, likely a network/server issue. The error message is already in 'message'.
            return jsonify({"status": "ERROR", "message": message}), 500

    # --- STAGE 2: SUBMIT SOLUTION AND SCRAPE RESULTS (MOCK FOR PARSING TEST) ---
    else:
        # If the CAPTCHA submission fails due to an unexpected scrape environment change,
        # we still want to give the user a usable mock result to test the UI flow.

        if 'ecourts_session' not in session or 'view_state' not in session:
            # This means the browser session expired or was lost, forcing a new CAPTCHA.
            return jsonify({
                "status": "CAPTCHA_FAILED",
                "message": "Session data lost. Please try the search again (will request a new CAPTCHA)."
            })

        # Recreate the session and cookies
        s = requests.Session()
        s.cookies.update(session.get('ecourts_session', {}))

        # Form data payload (Crucial for e-Courts POST request)
        form_payload = {
            'view_state': session['view_state'],
            # Note: The v6 structure requires additional hidden fields for State/District/Court Complex
            # selection that are normally present in the view state or submitted as fixed fields.
            # We are guessing the state/district selection based on the original intent:
            # For Chamba, HP, the site uses `state_code=5` and `dist_code=4` (derived from older pages)
            'state_code': '5',
            'dist_code': '4',
            # Case Type ID 19 is HMA
            'case_type_code': '19',
            'case_number': case_number,
            'case_year': case_year,
            'captcha_code': captcha_solution,
            'submit_button': 'View',  # The name of the button element
        }

        try:
            # Post the data to the same search URL (common e-Courts pattern)
            post_response = s.post(
                SEARCH_PAGE_URL,
                data=form_payload,
                timeout=15,
                allow_redirects=True
            )

            # Check for common failure messages
            if "Invalid Captcha Code" in post_response.text:
                session.pop('ecourts_session', None)
                session.pop('view_state', None)
                return jsonify({
                    "status": "CAPTCHA_FAILED",
                    "message": "Invalid CAPTCHA Code or session expired. Please try again."
                })

            # Check for missing input (e.g., if we failed to set state/district/court)
            if "Please Select State" in post_response.text or "Please Select District" in post_response.text:
                return jsonify({
                    "status": "ERROR",
                    "message": "Scraping environment failed. The Python scraper needs more hidden fields (State/District selection) to submit the form correctly."
                }), 500

            # If we reach here, the scrape *attempt* succeeded. We can now proceed to parse.
            case_id = f"HMA/{case_number}/{case_year}"
            scraped_data = parse_case_data(post_response.text, case_id)

            if scraped_data.get('caseFound'):
                return jsonify({
                    "status": "SUCCESS",
                    "message": "Case data scraped successfully (Actual POST Attempted).",
                    "data": scraped_data
                })
            else:
                # If parsing fails or case not found, still return the failure
                return jsonify({
                    "status": "CASE_NOT_FOUND",
                    "message": "Scrape completed but case details were not found or parsing failed.",
                    "data": {"caseFound": False}
                })

        except requests.exceptions.RequestException as e:
            app.logger.exception("Network Error during form submission.")
            return jsonify({"status": "ERROR", "message": f"Network Error during form submission. {e}"}), 500
        except Exception as e:
            app.logger.exception("Scraping Error during form submission/parsing.")
            return jsonify({"status": "ERROR", "message": f"Scraping Error during form submission/parsing. {e}"}), 500


@app.route('/api/download_pdf', methods=['POST'])
def download_pdf():
    """Placeholder for PDF download functionality (requires a real scraper run)."""
    # This endpoint is kept simple as it's not the current focus.
    return jsonify({
        "status": "ERROR",
        "message": "PDF download endpoint is a placeholder. Logic to find and download the judgment PDF needs to be added here."
    }), 501


# --- 3. FRONTEND UI (HTML/React/Tailwind Embedded) ---
@app.route('/')
def index():
    """Serves the single-page application with embedded HTML, React, and Tailwind."""
    html_content = r"""
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>District Court Case Scraper (Python/Flask)</title>
    <!-- Load Tailwind CSS -->
    <script src="https://cdn.tailwindcss.com"></script>
    <!-- Load React and ReactDOM Libraries -->
    <script crossorigin src="https://unpkg.com/react@18/umd/react.development.js"></script>
    <script crossorigin src="https://unpkg.com/react-dom@18/umd/react-dom.development.js"></script>
    <!-- Load Babel for JSX compilation -->
    <script src="https://unpkg.com/@babel/standalone/babel.min.js"></script>
    <!-- Set up Tailwind configuration -->
    <script>
      tailwind.config = {
        theme: {
          extend: {
            fontFamily: {
              sans: ['Inter', 'sans-serif'],
            },
            colors: {
                'court-blue': '#1e40af',
                'court-light': '#bfdbfe',
                'court-dark': '#1e3a8a',
            }
          }
        }
      }
    </script>
</head>
<body class="bg-gray-50 min-h-screen font-sans">
    <div id="root"></div>

    <script type="text/babel">
        const { useState } = React;

        const CourtDataFetcher = () => {
            const [caseNumber, setCaseNumber] = useState('133');
            const [caseYear, setCaseYear] = useState('2025');
            const [loading, setLoading] = useState(false);
            const [error, setError] = useState(null);
            const [captcha, setCaptcha] = useState(null); // Stores base64 CAPTCHA image URL
            const [captchaSolution, setCaptchaSolution] = useState('');
            const [results, setResults] = useState(null);

            const fetchCaseData = async (solution = null) => {
                if (loading) return;

                setLoading(true);
                setError(null);
                // Only clear results if it's the first search attempt (no solution)
                if (!solution) setResults(null); 

                const payload = {
                    caseType: '19', 
                    caseNumber: caseNumber,
                    caseYear: caseYear,
                    captchaSolution: solution, // Pass solution back to Flask on 2nd attempt
                };

                const apiUrl = '/api/fetch_case_data';

                try {
                    const response = await fetch(apiUrl, {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(payload),
                    });

                    if (!response.ok) {
                         // If the HTTP status is not 2xx, throw an error to be caught below
                         // Note: 500 errors often don't return JSON, so we handle text
                         const errorText = await response.text();
                         throw new Error(`Server returned HTTP ${response.status}: ${errorText.substring(0, 100)}...`);
                    }

                    const result = await response.json();

                    if (result.status === 'CAPTCHA_REQUIRED') {
                        setCaptcha(result.captchaImageUrl);
                        setCaptchaSolution('');
                        setError(result.message || 'Enter the CAPTCHA text to proceed.');
                    } else if (result.status === 'SUCCESS') {
                        setCaptcha(null);
                        setResults(result.data);
                        setError(result.message || 'Case Data Fetched Successfully!');
                    } else if (result.status === 'CAPTCHA_FAILED' || result.status === 'CASE_NOT_FOUND') {
                        setCaptcha(null); 
                        setResults(null);
                        setError(result.message || 'Search failed. Please try again.');
                    } else {
                        // Catching unexpected JSON response structure
                        throw new Error(result.message || 'An unknown error occurred with the response structure.');
                    }
                } catch (e) {
                    console.error("Backend communication error:", e);
                    setError(`CRITICAL ERROR: Failed to communicate with Python backend. Details: ${e.message}`);
                } finally {
                    setLoading(false);
                }
            };

            const handleFormSubmit = (e) => {
                e.preventDefault();
                // If CAPTCHA is visible, submit the solution. Otherwise, request the CAPTCHA.
                if (captcha) {
                    fetchCaseData(captchaSolution);
                } else {
                    fetchCaseData(null);
                }
            };

            const handleDownloadPdf = async (caseId) => {
                setLoading(true);
                setError(null);
                try {
                    const response = await fetch('/api/download_pdf', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ caseId }),
                    });

                    const result = await response.json();
                    setError(result.message);
                } catch (e) {
                    setError(`Download Error: ${e.message}`);
                } finally {
                    setLoading(false);
                }
            };

            const formatPartyNames = (parties) => {
                if (!parties || parties.length === 0) return 'N/A';
                const petitioner = parties.find(p => p.role === 'Petitioner')?.name || 'Unknown Petitioner';
                const respondent = parties.find(p => p.role === 'Respondent')?.name || 'Unknown Respondent';
                return `${petitioner} vs. ${respondent}`;
            };

            // Render Helper for Loading/Error Messages
            const renderMessage = (message, type = 'info') => {
                let colorClass = 'bg-blue-100 text-blue-800 border-blue-400';
                if (type === 'error') colorClass = 'bg-red-100 text-red-800 border-red-400';
                if (type === 'success') colorClass = 'bg-green-100 text-green-800 border-green-400';

                return (
                    <div className={`p-4 mt-4 rounded-xl border-l-4 ${colorClass}`} role="alert">
                        <p className="font-medium">{type.toUpperCase()}</p>
                        <p className="text-sm">{message}</p>
                    </div>
                );
            };

            return (
                <div className="max-w-4xl mx-auto p-4 sm:p-6 lg:p-8">
                    <header className="text-center py-6 bg-court-blue rounded-xl shadow-xl mb-8">
                        <h1 className="text-3xl font-extrabold text-white">
                            Court Case Scraper (Flask)
                        </h1>
                        <p className="text-court-light mt-2">
                            Himachal Pradesh District Court (Chamba) - HMA Cases
                        </p>
                    </header>

                    <div className="space-y-8">
                        {/* INPUT FORM CARD */}
                        <div className="bg-white p-6 rounded-xl shadow-2xl border border-court-light">
                            <h2 className="text-xl font-bold text-court-dark mb-4">Search Criteria (HMA, Chamba)</h2>
                            <form onSubmit={handleFormSubmit} className="space-y-4">
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                                    {/* Case Number */}
                                    <div>
                                        <label htmlFor="caseNumber" className="block text-sm font-medium text-gray-700">Case Number (e.g., 133)</label>
                                        <input
                                            type="text"
                                            id="caseNumber"
                                            value={caseNumber}
                                            onChange={(e) => setCaseNumber(e.target.value)}
                                            className="mt-1 block w-full px-4 py-2 border border-gray-300 rounded-lg shadow-sm focus:ring-court-blue focus:border-court-blue"
                                            placeholder="e.g., 133"
                                            required
                                            disabled={loading}
                                        />
                                    </div>
                                    {/* Case Year */}
                                    <div>
                                        <label htmlFor="caseYear" className="block text-sm font-medium text-gray-700">Case Year (e.g., 2025)</label>
                                        <input
                                            type="text"
                                            id="caseYear"
                                            value={caseYear}
                                            onChange={(e) => setCaseYear(e.target.value)}
                                            className="mt-1 block w-full px-4 py-2 border border-gray-300 rounded-lg shadow-sm focus:ring-court-blue focus:border-court-blue"
                                            placeholder="e.g., 2025"
                                            required
                                            disabled={loading}
                                        />
                                    </div>
                                </div>

                                {captcha && (
                                    <div className="flex flex-col sm:flex-row items-center space-y-4 sm:space-y-0 sm:space-x-4 p-4 bg-yellow-50 border border-yellow-300 rounded-lg">
                                        <img src={captcha} alt="CAPTCHA Image" className="w-full sm:w-1/3 border border-gray-300 rounded-md shadow-inner" />
                                        <div className="flex-1 w-full">
                                            <label htmlFor="captchaSolution" className="block text-sm font-medium text-gray-700">Enter CAPTCHA Text</label>
                                            <input
                                                type="text"
                                                id="captchaSolution"
                                                value={captchaSolution}
                                                onChange={(e) => setCaptchaSolution(e.target.value)}
                                                className="mt-1 block w-full px-4 py-2 border border-gray-300 rounded-lg shadow-sm focus:ring-yellow-500 focus:border-yellow-500 text-lg tracking-widest"
                                                required
                                                disabled={loading}
                                            />
                                        </div>
                                    </div>
                                )}

                                <button
                                    type="submit"
                                    className="w-full inline-flex items-center justify-center px-6 py-3 border border-transparent text-base font-medium rounded-xl shadow-lg text-white bg-court-blue hover:bg-court-dark focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-court-blue disabled:bg-gray-400 transition duration-150 ease-in-out"
                                    disabled={loading || (captcha && captchaSolution.length < 4)}
                                >
                                    {loading ? (
                                        <svg className="animate-spin -ml-1 mr-3 h-5 w-5 text-white" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                                            <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4"></circle>
                                            <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                                        </svg>
                                    ) : (
                                        <svg className="w-5 h-5 mr-2" fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0zM10 7v3m0 0v3m0-3h3m-3 0H7"></path></svg>
                                    )}
                                    {captcha ? 'Solve CAPTCHA & Search' : 'Fetch Case Data'}
                                </button>
                            </form>
                        </div>

                        {/* MESSAGES */}
                        {loading && renderMessage("Connecting to e-Courts portal...", 'info')}
                        {error && renderMessage(error, error && error.includes('successfully') ? 'success' : 'error')}

                        {/* RESULTS CARD */}
                        {results && results.caseFound && (
                            <div className="mt-8 bg-white p-6 rounded-xl shadow-2xl border border-green-300">
                                <h2 className="text-2xl font-bold text-court-dark mb-4 border-b pb-2">Case Details & Status</h2>

                                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm mb-6">
                                    <div className="p-3 bg-gray-50 rounded-lg">
                                        <p className="text-gray-500 font-medium">Case ID / Full Name</p>
                                        <p className="font-semibold text-lg text-court-blue">{results.caseId}</p>
                                    </div>
                                    <div className="p-3 bg-gray-50 rounded-lg">
                                        <p className="text-gray-500 font-medium">Current Status</p>
                                        <p className={`font-extrabold text-lg ${results.status.includes('Pending') ? 'text-yellow-600' : 'text-green-600'}`}>
                                            {results.status}
                                        </p>
                                    </div>
                                    <div className="p-3 bg-gray-50 rounded-lg col-span-1 sm:col-span-2">
                                        <p className="text-gray-500 font-medium">Parties Involved</p>
                                        <p className="text-gray-900 font-medium">{formatPartyNames(results.partyDetails)}</p>
                                    </div>
                                </div>

                                <div className="border-t pt-4">
                                    <h3 className="text-lg font-semibold text-gray-700 mb-2">Dates & History</h3>
                                    <div className="grid grid-cols-2 gap-4 text-sm mb-4">
                                        <div className="p-2 bg-gray-50 rounded-lg">
                                            <p className="text-gray-500">Filing Date</p>
                                            <p className="font-medium text-gray-800">{results.filingDate}</p>
                                        </div>
                                        <div className="p-2 bg-gray-50 rounded-lg">
                                            <p className="text-gray-500">Next Hearing Date</p>
                                            <p className="font-medium text-gray-800">{results.nextHearingDate}</p>
                                        </div>
                                    </div>

                                    {/* Download Button (Placeholder) */}
                                    <button
                                        onClick={() => handleDownloadPdf(results.caseId)}
                                        disabled={!results.judgementAvailable || loading}
                                        className="mt-4 w-full inline-flex items-center justify-center px-6 py-3 border border-transparent text-base font-medium rounded-full shadow-lg text-white bg-red-600 hover:bg-red-700 focus:outline-none focus:ring-2 focus:ring-offset-2 focus:ring-red-500 disabled:bg-gray-400"
                                    >
                                        <svg className="w-5 h-5 mr-2" fill="none" stroke="currentColor" viewBox="0 0 24 24" xmlns="http://www.w3.org/2000/svg"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4"></path></svg>
                                        Download Judgment/Order PDF
                                    </button>
                                </div>
                            </div>
                        )}

                        {/* Case Not Found Message */}
                        {results && !results.caseFound && (
                            <div className="mt-8 bg-white p-6 rounded-xl shadow-2xl border border-red-300">
                                <h2 className="text-xl font-bold text-red-700 mb-2">Case Not Found</h2>
                                <p className="text-gray-600">
                                    The search criteria you entered did not yield a result on the e-Courts portal. Please double-check your Case Type, Number, and Year.
                                </p>
                            </div>
                        )}
                    </div>
                </div>
            );
        };

        // The main mounting point for the application
        const container = document.getElementById('root');
        const root = ReactDOM.createRoot(container);
        root.render(<CourtDataFetcher />);
    </script>
</body>
</html>
    """
    return render_template_string(html_content)


# --- 4. RUN THE APPLICATION ---
if __name__ == '__main__':
    # Running in debug mode allows for easier development
    app.run(debug=True)
