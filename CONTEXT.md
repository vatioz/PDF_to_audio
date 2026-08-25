# Document-to-audio context

This context defines the language for converting personal reading material into one playable speech audio artifact per conversion job.

## Language

**Conversion job**:
A single request to turn one source into one audio artifact.
_Avoid_: Task, run

**Source**:
The material submitted for a conversion job; currently either a PDF document or a public web page.
_Avoid_: Input, asset

**PDF source**:
A document supplied to the application as a PDF file.
_Avoid_: File, upload

**Web page source**:
A publicly fetchable HTTP or HTTPS page whose article body can be extracted for conversion without authentication.
_Avoid_: Website, URL

**Audio artifact**:
The generated speech audio associated with a conversion job, available for playback or download.
_Avoid_: Result, output file

**Current player**:
The page player for the most recently completed conversion job.
_Avoid_: Media queue, audio queue

**Job history**:
The record of conversion jobs and their outcomes, including enough source information to identify a personal reading item.
_Avoid_: Archive, library

**Article body**:
The main readable content of a web page, excluding surrounding navigation, advertising, and unrelated page chrome.
_Avoid_: Raw HTML, page text
