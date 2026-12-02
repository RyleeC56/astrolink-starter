"""
=====================================================================
  THIS IS ASTROLINK'S CURRENT SYSTEM. IT IS WHAT YOU ARE REPLACING.
=====================================================================

Every operator runs this script from a terminal to control satellites.
Read it and notice:

  - Everyone uses the SAME password (it's right there in the code)
  - It doesn't record WHO sent the command
  - Anyone with the password can send ANY command, including deorbit
  - There's no "are you sure?" and no second person checking
  - If you typo the satellite name, it just goes to the wrong satellite

That's how the intern hit AL-07 instead of AL-08, and how Taylor Garcia
kept sending commands from home after leaving the company.

Try it (from the project folder):

    docker compose exec web python legacy/send_command.py AL-02 ping
    docker compose exec web python legacy/send_command.py AL-02 antenna_point 90

It will ask for the shared password: astrolink2024
"""

import getpass
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app
from app.models import db, Satellite, CommandLog, User
from app.simulator import COMMANDS, execute_command

'''SHARED_PASSWORD = "astrolink2024"  # everyone on the ops team knows this
'''

#checks if there is a ticket with the same command already
def duplicate_ticket(sat, command, parameter, sender):
    return (
        CommandLog.query
        .filter_by(
            satellite_id=sat.id,
            user_id=sender.id,  # never reuse someone else's ticket/approval
            command_type=command,
            parameter=parameter,
        )
        .filter(CommandLog.status.in_(("pending", "approved")))
        .first()
    )


#gets the user
def who():
    username = input('username: ').strip()
    password = getpass.getpass('password: ')
    user = User.query.filter_by(username=username).first()
    if user is None or not user.check_password(password) or not user.is_active:
        print('Not allowed')
        sys.exit(1)
    return user

#makes ticket 
def ticket_request(sat, command, parameter,sender):
    if command not in COMMANDS:
        print ('Invalid command')
        sys.exit(1)
    ticket = CommandLog(satellite=sat, user=sender, command_type=command, parameter=parameter, status="pending")
    db.session.add(ticket)
    db.session.commit()
    return ticket

#prints ticket info
def view_ticket(ticket):
    print (f'Ticket {ticket.id}: {ticket.user.username} wants to run {ticket.command_type} on satellite {ticket.satellite.name}. Status: {ticket.status}')

#approves ticket
def approval(ticket):
    print('Approver 1:')
    approver1 = who()
    print('Approver 2:')
    approver2 = who()

    if approver1.id == approver2.id:
        print("Two different approvers are required")
        sys.exit(1)

    if ticket.user_id in (approver1.id, approver2.id):
        print("Not allowed to approve your own ticket")
        sys.exit(1)

    if not (approver1.can_authorize and approver2.can_authorize):
        print("Not allowed to authorize change")
        sys.exit(1)

    confirm = input(f'change satellite named {ticket.satellite.name} using command {ticket.command_type}? (Y/N) ').strip().lower()
    if confirm not in {'y', 'yes'}:
        print('cancelled')
        sys.exit(1)
    ticket.authorized_id = approver1.id
    ticket.authorized_id_2 = approver2.id
    ticket.authorized_at = datetime.now(timezone.utc)
    ticket.status = 'approved'
    db.session.commit()
    print(f"Ticket {ticket.id} approved by {approver1.username} and {approver2.username}")
    
    
def main():
    if len(sys.argv) < 3:
        print("Usage: python legacy/send_command.py <SATELLITE> <COMMAND> [PARAMETER]")
        print("Commands:", ", ".join(COMMANDS))
        sys.exit(1)

    sat_name, command = sys.argv[1].upper(), sys.argv[2]
    parameter = sys.argv[3] if len(sys.argv) > 3 else None


    app = create_app()
    with app.app_context():
        sat = Satellite.query.filter_by(name=sat_name).first()
        if not sat:
            print(f"No satellite named {sat_name}")
            sys.exit(1)

        try:
            #makes new ticket every time?
            confirmed = input(f'Request to change satellite named {sat_name} using command {command}? ')

            if confirmed.strip().lower() not in {'y', 'yes'}:
                print('Cancelled')
                sys.exit(1)

            print('Requester:')
            sender = who()

            ticket = duplicate_ticket(sat, command, parameter, sender)
            if ticket:
                print(f"Using existing ticket {ticket.id} (status: {ticket.status})")
            else:
                ticket = ticket_request(sat, command, parameter, sender)
            
            if ticket.status == "pending":
                approval(ticket)  # sets status to 'approved' or exits

            if ticket.status != "approved":
                view_ticket(ticket)
                sys.exit(1)

            try:
                print(execute_command(sat, command, parameter))
            except ValueError as e:
                ticket.status = "failed"
                db.session.commit()
                print(f"Error: {e}")
                sys.exit(1)

            ticket.status = "executed"
            db.session.commit()
            sys.exit(0)
        except ValueError as e:
            print(f"Error: {e}")
            sys.exit(1)
        

if __name__ == "__main__":
    main()
