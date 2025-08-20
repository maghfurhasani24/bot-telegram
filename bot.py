import os
import re
import io
import asyncio
import logging
import math
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, Document
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes
from telegram.constants import ParseMode
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import ConnectionFailure, DuplicateKeyError

# Configure logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Bot Token - Replace with your bot token
BOT_TOKEN = "8459700617:AAGQpuXUFIcJXWvxk6GqLm1vR20ih5a8O6s"

# MongoDB Configuration
MONGODB_URI = "mongodb+srv://users:maghfur1999@cluster0.ymmwiws.mongodb.net/?retryWrites=true&w=majority&appName=Cluster0"
DATABASE_NAME = "bot-cv"
USERS_COLLECTION = "users"

# MongoDB Client
mongodb_client = None
database = None
users_collection = None

async def init_mongodb():
    """Initialize MongoDB connection."""
    global mongodb_client, database, users_collection
    try:
        mongodb_client = AsyncIOMotorClient(MONGODB_URI)
        # Test connection
        await mongodb_client.admin.command('ping')
        database = mongodb_client[DATABASE_NAME]
        users_collection = database[USERS_COLLECTION]
        
        # Create index for user_id (unique)
        await users_collection.create_index("user_id", unique=True)
        
        # Initialize with owner if not exists
        owner_user = {
            "user_id": 6753249126,
            "name": "Owner",
            "expired": "unlimited",
            "role": "admin",
            "created_at": datetime.utcnow(),
            "updated_at": datetime.utcnow()
        }
        
        try:
            await users_collection.insert_one(owner_user)
            logger.info("Owner user created in MongoDB")
        except DuplicateKeyError:
            logger.info("Owner user already exists in MongoDB")
        
        logger.info("MongoDB connected successfully")
        return True
    except ConnectionFailure as e:
        logger.error(f"Failed to connect to MongoDB: {e}")
        return False

class UserManager:
    """MongoDB User Management Class."""
    
    @staticmethod
    async def get_user(user_id: int) -> Optional[Dict]:
        """Get user by ID."""
        try:
            user = await users_collection.find_one({"user_id": user_id})
            return user
        except Exception as e:
            logger.error(f"Error getting user {user_id}: {e}")
            return None
    
    @staticmethod
    async def create_user(user_data: Dict) -> bool:
        """Create new user."""
        try:
            user_data["created_at"] = datetime.utcnow()
            user_data["updated_at"] = datetime.utcnow()
            await users_collection.insert_one(user_data)
            logger.info(f"User {user_data['user_id']} created successfully")
            return True
        except DuplicateKeyError:
            logger.error(f"User {user_data['user_id']} already exists")
            return False
        except Exception as e:
            logger.error(f"Error creating user: {e}")
            return False
    
    @staticmethod
    async def update_user(user_id: int, update_data: Dict) -> bool:
        """Update existing user."""
        try:
            update_data["updated_at"] = datetime.utcnow()
            result = await users_collection.update_one(
                {"user_id": user_id},
                {"$set": update_data}
            )
            if result.modified_count > 0:
                logger.info(f"User {user_id} updated successfully")
                return True
            return False
        except Exception as e:
            logger.error(f"Error updating user {user_id}: {e}")
            return False
    
    @staticmethod
    async def delete_user(user_id: int) -> bool:
        """Delete user."""
        try:
            result = await users_collection.delete_one({"user_id": user_id})
            if result.deleted_count > 0:
                logger.info(f"User {user_id} deleted successfully")
                return True
            return False
        except Exception as e:
            logger.error(f"Error deleting user {user_id}: {e}")
            return False
    
    @staticmethod
    async def get_all_users() -> List[Dict]:
        """Get all users."""
        try:
            cursor = users_collection.find({}).sort("created_at", -1)
            users = await cursor.to_list(length=None)
            return users
        except Exception as e:
            logger.error(f"Error getting all users: {e}")
            return []
    
    @staticmethod
    async def get_users_count() -> int:
        """Get total users count."""
        try:
            count = await users_collection.count_documents({})
            return count
        except Exception as e:
            logger.error(f"Error getting users count: {e}")
            return 0

async def check_user_access(user_id: int) -> Dict[str, Any]:
    """Check if user has access and return user info."""
    try:
        user = await UserManager.get_user(user_id)
        
        if not user:
            return {"authorized": False, "reason": "not_authorized"}
        
        # Check if user has unlimited access
        if user["expired"].lower() == "unlimited":
            return {
                "authorized": True, 
                "user_info": user,
                "days_remaining": "unlimited",
                "is_unlimited": True
            }
        
        # Check regular expiration
        try:
            expired_date = datetime.strptime(user["expired"], "%Y-%m-%d").date()
            current_date = datetime.now().date()
            
            if current_date > expired_date:
                return {"authorized": False, "reason": "expired", "expired_date": user["expired"]}
            
            return {
                "authorized": True, 
                "user_info": user,
                "days_remaining": (expired_date - current_date).days,
                "is_unlimited": False
            }
        except ValueError:
            # Handle invalid date format
            return {"authorized": False, "reason": "invalid_date"}
    except Exception as e:
        logger.error(f"Error checking user access: {e}")
        return {"authorized": False, "reason": "system_error"}

class VCFTools:
    @staticmethod
    def clean_text(text):
        """Remove non-ASCII characters from text."""
        return re.sub(r'[^\x00-\x7F]+', '', text)

    @staticmethod
    def parse_filename_with_number(filename):
        """
        Parse filename to extract base name and starting number.
        Supports formats like:
        - "(21) mantap" -> prefix="", suffix="mantap", start=21, format="prefix"
        - "mantap (21)" -> prefix="mantap", suffix="", start=21, format="suffix" 
        - "mantap (21) sekali" -> prefix="mantap", suffix="sekali", start=21, format="middle"
        """
        # Remove .vcf extension if present
        if filename.endswith('.vcf'):
            filename = filename[:-4]
        
        # Pattern to match (number) anywhere in the filename
        pattern = r'^(.*?)\s*\((\d+)\)\s*(.*)$'
        match = re.match(pattern, filename)
        
        if match:
            prefix = match.group(1).strip()  # Part before (number)
            number = int(match.group(2))     # The number in parentheses
            suffix = match.group(3).strip()  # Part after (number)
            
            if prefix and suffix:
                # Format: "mantap (21) sekali" -> "mantap 21 sekali"
                format_type = "middle"
            elif prefix and not suffix:
                # Format: "mantap (21)" -> "mantap 21"
                format_type = "suffix"
            elif not prefix and suffix:
                # Format: "(21) mantap" -> "21 mantap"
                format_type = "prefix"
            else:
                # Just "(21)" -> "contacts 21"
                prefix = "contacts"
                format_type = "suffix"
            
            return prefix, suffix, number, format_type
        else:
            # No (number) pattern found
            return filename, "", 1, "suffix"

    @staticmethod
    def generate_filename(base_name, file_number, format_type):
        """Generate filename based on format type and file number."""
        if format_type == "prefix":
            return f"{file_number} {base_name}"
        elif format_type == "middle":
            # For middle format, we need to split the base_name again
            # Since we joined prefix and suffix, we need to handle this carefully
            # For now, we'll place the number at the beginning for simplicity
            return f"{base_name} {file_number}"
        else:  # suffix (default)
            return f"{base_name} {file_number}"

    @staticmethod
    def normalize_content(content):
        """Normalize content to consistent string format."""
        if isinstance(content, bytearray):
            content = bytes(content)
        
        if isinstance(content, bytes):
            try:
                return content.decode('utf-8', errors='ignore')
            except Exception:
                return content.decode('latin-1', errors='ignore')
        
        return str(content) if content is not None else ""

    @staticmethod
    def txt_to_vcf(numbers, output_filename, split_size=None, split_files=None, country_code=None, start_counter=1, contact_name_template=None):
        """
        Convert text contacts to VCF format and return as bytes.
        
        Args:
            numbers: List of (name, number) tuples
            output_filename: Base filename for output
            split_size: Number of contacts per file (takes priority over split_files)
            split_files: Number of files to create (only used if split_size is None)
            country_code: Country code to prepend to numbers
            start_counter: Starting counter for contact names
            contact_name_template: Template for contact names
        """
        total_contacts = len(numbers)
        
        # Determine split strategy
        if split_size is not None:
            # Split by contact count (existing behavior)
            chunks = [numbers[i:i + split_size] for i in range(0, total_contacts, split_size)]
        elif split_files is not None and split_files > 1:
            # Split by file count (improved logic)
            if split_files > total_contacts:
                # If requested files > contacts, create one file per contact
                chunks = [[contact] for contact in numbers]
            else:
                # Calculate contacts per file more accurately
                base_contacts_per_file = total_contacts // split_files
                extra_contacts = total_contacts % split_files
                
                chunks = []
                start_idx = 0
                
                for i in range(split_files):
                    # Distribute extra contacts to first few files
                    contacts_in_this_file = base_contacts_per_file + (1 if i < extra_contacts else 0)
                    end_idx = start_idx + contacts_in_this_file
                    
                    # Ensure we don't exceed total contacts
                    if end_idx > total_contacts:
                        end_idx = total_contacts
                    
                    if start_idx < total_contacts:
                        chunk = numbers[start_idx:end_idx]
                        if chunk:  # Only add non-empty chunks
                            chunks.append(chunk)
                        start_idx = end_idx
                    
                    # Break if we've processed all contacts
                    if start_idx >= total_contacts:
                        break
        else:
            # No splitting - single file
            chunks = [numbers]
        
        vcf_files = []
        
        # Parse the filename to get prefix, suffix, starting number and format type
        prefix, suffix, file_start_counter, format_type = VCFTools.parse_filename_with_number(output_filename)
        contact_start_counter = start_counter
        
        for idx, chunk in enumerate(chunks):
            if len(chunks) > 1:
                # Multiple files - generate filename based on format type
                current_file_number = file_start_counter + idx
                if format_type == "prefix":
                    # Format: "(21) mantap" -> "21 mantap.vcf", "22 mantap.vcf"
                    vcf_filename = f"{current_file_number} {suffix}.vcf"
                elif format_type == "middle":
                    # Format: "mantap (21) sekali" -> "mantap 21 sekali.vcf", "mantap 22 sekali.vcf"
                    vcf_filename = f"{prefix} {current_file_number} {suffix}.vcf"
                else:  # suffix (default)
                    # Format: "mantap (21)" -> "mantap 21.vcf", "mantap 22.vcf"
                    vcf_filename = f"{prefix} {current_file_number}.vcf"
            else:
                # Single file - use original logic with parsed format
                if file_start_counter != 1:  # If we found a (number) pattern
                    if format_type == "prefix":
                        vcf_filename = f"{file_start_counter} {suffix}.vcf"
                    elif format_type == "middle":
                        vcf_filename = f"{prefix} {file_start_counter} {suffix}.vcf"
                    else:  # suffix
                        vcf_filename = f"{prefix} {file_start_counter}.vcf"
                else:
                    # No number pattern found, use original filename
                    if format_type == "middle":
                        vcf_filename = f"{prefix} {suffix}.vcf"
                    else:
                        vcf_filename = f"{prefix}.vcf" if prefix else f"{suffix}.vcf"
            
            vcf_content = io.StringIO()
            
            # Calculate the starting counter for this chunk
            # For multiple files, each file starts numbering from 1 
            # unless we want continuous numbering across files
            if len(chunks) > 1:
                # Reset counter for each file (standard behavior)
                chunk_start_counter = contact_start_counter
            else:
                # For single file, use the original logic
                chunk_start_counter = contact_start_counter
            
            counter = navy_counter = chunk_start_counter
            
            for name, number in chunk:
                name = VCFTools.clean_text(name)
                number = VCFTools.clean_text(number)
                
                vcf_content.write("BEGIN:VCARD\nVERSION:3.0\n")
                
                # Use custom name template if provided
                if contact_name_template:
                    contact_name = contact_name_template.replace("{counter}", f"{counter:03d}").replace("{number}", str(counter))
                    vcf_content.write(f"N:{contact_name};;;\nFN:{contact_name}\n")
                elif name == "NAVY":
                    vcf_content.write(f"N:{name} {navy_counter:03d};;;\nFN:{name} {navy_counter:03d}\n")
                    navy_counter += 1
                else:
                    vcf_content.write(f"N:{name} {counter:03d};;;\nFN:{name} {counter:03d}\n")
                
                counter += 1
                
                phone_number = f"+{country_code}{number.strip().lstrip('+')}" if country_code else f"+{number.strip().lstrip('+')}"
                vcf_content.write(f"TEL;TYPE=CELL:{phone_number}\nEND:VCARD\n")
            
            vcf_files.append((vcf_filename, vcf_content.getvalue().encode('utf-8')))
            vcf_content.close()
        
        return vcf_files

    @staticmethod
    def merge_vcf_files(vcf_contents, output_filename):
        """Merge multiple VCF contents into one."""
        merged_content = io.StringIO()
        
        for content in vcf_contents:
            content_str = VCFTools.normalize_content(content)
            merged_content.write(content_str)
        
        result = merged_content.getvalue().encode('utf-8')
        merged_content.close()
        return result

    @staticmethod
    def split_vcf(vcf_content, split_size, start_number=1, add_space=False, base_filename="split"):
        """Split a VCF content into smaller files."""
        content_str = VCFTools.normalize_content(vcf_content)
        
        contacts = []
        current_contact = []
        
        for line in content_str.splitlines():
            current_contact.append(line + '\n')
            if line.strip() == "END:VCARD":
                contacts.append(current_contact)
                current_contact = []
        
        vcf_files = []
        
        for idx in range(0, len(contacts), split_size):
            chunk = contacts[idx:idx + split_size]
            part_suffix = f"{start_number + (idx // split_size)}"
            space_str = " " if add_space else ""
            vcf_filename = f"{base_filename}{space_str}{part_suffix}.vcf"
            
            content = ''.join([line for contact in chunk for line in contact])
            vcf_files.append((vcf_filename, content.encode('utf-8')))
        
        return vcf_files

    @staticmethod
    def split_multiple_vcf_files(vcf_files_data, split_size, start_number=1, add_space=False):
        """Split multiple VCF files and return organized results."""
        results = []
        
        for filename, vcf_content in vcf_files_data:
            # Remove .vcf extension for base filename
            base_filename = filename[:-4] if filename.endswith('.vcf') else filename
            
            # Split this VCF file
            split_files = VCFTools.split_vcf(
                vcf_content, 
                split_size, 
                start_number, 
                add_space, 
                base_filename
            )
            
            results.extend(split_files)
        
        return results

    @staticmethod
    def vcf_to_txt(vcf_contents):
        """Convert VCF contents to TXT with phone numbers."""
        all_phone_numbers = []
        
        for vcf_content in vcf_contents:
            content_str = VCFTools.normalize_content(vcf_content)
            
            # Process each line to find phone numbers
            for line in content_str.splitlines():
                line = line.strip()
                if line.startswith("TEL"):
                    parts = line.split(":", 1)
                    if len(parts) == 2:
                        phone_number = parts[1].strip()
                        # Clean up the phone number
                        if phone_number:
                            all_phone_numbers.append(phone_number)
        
        # Join all phone numbers and return as bytes
        result = '\n'.join(all_phone_numbers)
        return result.encode('utf-8')

    @staticmethod
    def extract_whatsapp_group_ids(links):
        """Extract WhatsApp group links and return as text."""
        valid_links = []
        
        for link in links.splitlines():
            link = link.strip()
            if link and link.startswith("https://chat.whatsapp.com/"):
                valid_links.append(link)
        
        return '\n'.join(valid_links).encode('utf-8')

    @staticmethod
    def merge_txt_files_for_vcf(txt_contents):
        """Merge multiple TXT contents for VCF conversion, preserving format and structure."""
        merged_lines = []
        
        for txt_content in txt_contents:
            content_str = VCFTools.normalize_content(txt_content)
            
            # Add each line from the file, preserving structure
            for line in content_str.splitlines():
                line = line.strip()
                if line:  # Only add non-empty lines
                    merged_lines.append(line)
        
        return '\n'.join(merged_lines)

class VCFTelegramBot:
    def __init__(self):
        self.user_data: Dict[int, Dict[str, Any]] = {}
        self.user_files: Dict[int, List[tuple]] = {}

    def escape_markdown(self, text):
        """Escape markdown special characters."""
        if not text:
            return text
        
        # Characters that need to be escaped in Telegram Markdown
        escape_chars = ['_', '*', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']
        
        for char in escape_chars:
            text = text.replace(char, f'\\{char}')
        
        return text

    def get_main_menu(self, is_admin=False):
        """Create main menu keyboard."""
        keyboard = [
            [
                InlineKeyboardButton("📝 TXT to VCF", callback_data="txt_to_vcf"),
                InlineKeyboardButton("✂️ Split VCF", callback_data="split_vcf")
            ],
            [
                InlineKeyboardButton("🔗 Merge VCF", callback_data="merge_vcf"),
                InlineKeyboardButton("📄 VCF to TXT", callback_data="vcf_to_txt")
            ],
            [
                InlineKeyboardButton("📞 WhatsApp Links", callback_data="whatsapp_links"),
                InlineKeyboardButton("ℹ️ Help", callback_data="help")
            ],
            [
                InlineKeyboardButton("👤 Account", callback_data="my_account")
            ]
        ]
        
        # Add admin panel for admin users
        if is_admin:
            keyboard.append([
                InlineKeyboardButton("🛠️ Admin Panel", callback_data="admin_panel")
            ])
        
        return InlineKeyboardMarkup(keyboard)

    def get_admin_menu(self):
        """Create admin menu keyboard."""
        keyboard = [
            [
                InlineKeyboardButton("👥 Users", callback_data="admin_users"),
                InlineKeyboardButton("📊 Stats", callback_data="admin_stats")
            ],
            [
                InlineKeyboardButton("➕ Add User", callback_data="admin_add_user"),
                InlineKeyboardButton("🔍 Search", callback_data="admin_search_user")
            ],
            [
                InlineKeyboardButton("🔙 Back", callback_data="main_menu")
            ]
        ]
        return InlineKeyboardMarkup(keyboard)

    def get_unauthorized_menu(self):
        """Create menu for unauthorized users."""
        keyboard = [
            [InlineKeyboardButton("📞 Contact Admin", url="https://t.me/your_admin_username")]
        ]
        return InlineKeyboardMarkup(keyboard)

    def get_continue_menu(self, is_admin=False):
        """Create continue menu after process completion."""
        keyboard = [
            [
                InlineKeyboardButton("🔄 Use Again", callback_data="main_menu"),
                InlineKeyboardButton("👤 Account", callback_data="my_account")
            ]
        ]
        
        if is_admin:
            keyboard.append([
                InlineKeyboardButton("🛠️ Admin Panel", callback_data="admin_panel")
            ])
        
        return InlineKeyboardMarkup(keyboard)

    async def check_authorization(self, update: Update) -> bool:
        """Check if user is authorized to use the bot."""
        user_id = update.effective_user.id
        access_info = await check_user_access(user_id)
        
        if not access_info["authorized"]:
            if access_info["reason"] == "not_authorized":
                await update.effective_message.reply_text(
                    "❌ **Akses Ditolak**\n\n"
                    "Anda tidak memiliki akses untuk menggunakan bot ini.\n"
                    "Silakan hubungi admin untuk mendapatkan akses.\n\n"
                    f"Your ID: `{user_id}`",
                    reply_markup=self.get_unauthorized_menu(),
                    parse_mode=ParseMode.MARKDOWN
                )
            elif access_info["reason"] == "expired":
                await update.effective_message.reply_text(
                    "⏰ **Akses Expired**\n\n"
                    f"Akses Anda telah expired pada: **{access_info['expired_date']}**\n"
                    "Silakan hubungi admin untuk memperpanjang akses.\n\n"
                    f"Your ID: `{user_id}`",
                    reply_markup=self.get_unauthorized_menu(),
                    parse_mode=ParseMode.MARKDOWN
                )
            elif access_info["reason"] == "invalid_date":
                await update.effective_message.reply_text(
                    "❌ **Error Konfigurasi**\n\n"
                    "Terjadi kesalahan pada konfigurasi akses Anda.\n"
                    "Silakan hubungi admin.\n\n"
                    f"Your ID: `{user_id}`",
                    reply_markup=self.get_unauthorized_menu(),
                    parse_mode=ParseMode.MARKDOWN
                )
            elif access_info["reason"] == "system_error":
                await update.effective_message.reply_text(
                    "❌ **System Error**\n\n"
                    "Terjadi kesalahan sistem. Silakan coba lagi nanti.\n\n"
                    f"Your ID: `{user_id}`",
                    reply_markup=self.get_unauthorized_menu(),
                    parse_mode=ParseMode.MARKDOWN
                )
            return False
        
        return True

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Start command handler."""
        # Check authorization first
        if not await self.check_authorization(update):
            return
        
        user_id = update.effective_user.id
        access_info = await check_user_access(user_id)
        user_info = access_info["user_info"]
        days_remaining = access_info["days_remaining"]
        is_unlimited = access_info.get("is_unlimited", False)
        is_admin = user_info.get("role") == "admin"
        
        self.user_data[user_id] = {}
        self.user_files[user_id] = []
        
        # Status message berdasarkan jenis akses
        if is_unlimited:
            status_msg = "🌟 **Unlimited Access**"
        else:
            if days_remaining <= 7:
                status_msg = f"⚠️ **{days_remaining} hari tersisa**"
            elif days_remaining <= 30:
                status_msg = f"🔔 **{days_remaining} hari tersisa**"
            else:
                status_msg = f"✅ **Aktif ({days_remaining} hari)**"
        
        admin_badge = " 🛠️" if is_admin else ""
        
        welcome_text = f"""🔧 **VCF Tools Bot**

Selamat datang **{user_info['name']}**! ({user_info['role'].title()}{admin_badge})
{status_msg}

📝 **TXT to VCF** - Konversi nomor ke VCF
✂️ **Split VCF** - Bagi file VCF
🔗 **Merge VCF** - Gabungkan file VCF  
📄 **VCF to TXT** - Ekstrak nomor
📞 **WhatsApp Links** - Filter link grup

Pilih fitur yang ingin digunakan:"""
        
        await update.message.reply_text(
            welcome_text,
            reply_markup=self.get_main_menu(is_admin),
            parse_mode=ParseMode.MARKDOWN
        )
    
    async def button_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle button callbacks."""
        # Check authorization first
        if not await self.check_authorization(update):
            return
        
        query = update.callback_query
        await query.answer()
        
        user_id = query.from_user.id
        data = query.data
        
        if user_id not in self.user_data:
            self.user_data[user_id] = {}
        
        # Check if user is admin for admin functions
        access_info = await check_user_access(user_id)
        is_admin = access_info.get("user_info", {}).get("role") == "admin"
        
        if data == "main_menu":
            await self.show_main_menu(query, is_admin)
        elif data == "txt_to_vcf":
            await self.start_txt_to_vcf(query)
        elif data == "split_vcf":
            await self.start_split_vcf(query)
        elif data == "merge_vcf":
            await self.start_merge_vcf(query)
        elif data == "vcf_to_txt":
            await self.start_vcf_to_txt(query)
        elif data == "whatsapp_links":
            await self.start_whatsapp_links(query)
        elif data == "help":
            await self.show_help(query)
        elif data == "my_account":
            await self.show_account_info(query)
        elif data == "process_vcf_simple":
            await self.process_vcf_simple(query)
        elif data == "process_vcf_advanced":
            await self.ask_vcf_parameters(query)
        # Admin functions
        elif data == "admin_panel" and is_admin:
            await self.show_admin_panel(query)
        elif data == "admin_users" and is_admin:
            await self.show_admin_users(query)
        elif data == "admin_stats" and is_admin:
            await self.show_admin_stats(query)
        elif data == "admin_add_user" and is_admin:
            await self.start_add_user(query)
        elif data == "admin_search_user" and is_admin:
            await self.start_search_user(query)
        elif data.startswith("admin_user_") and is_admin:
            await self.handle_admin_user_action(query, data)
        elif data.startswith("admin_delete_") and is_admin:
            await self.handle_admin_delete_user(query, data)
        elif data.startswith("admin_edit_") and is_admin:
            await self.handle_admin_edit_user(query, data)

    async def show_admin_panel(self, query):
        """Show admin panel."""
        text = """🛠️ **Admin Panel**

👥 **Users** - Kelola semua pengguna
📊 **Stats** - Statistik bot
➕ **Add User** - Tambah pengguna baru
🔍 **Search** - Cari pengguna"""
        
        await query.edit_message_text(
            text,
            reply_markup=self.get_admin_menu(),
            parse_mode=ParseMode.MARKDOWN
        )

    async def show_admin_users(self, query, page=0):
        """Show list of all users with pagination."""
        try:
            users = await UserManager.get_all_users()
            
            if not users:
                await query.edit_message_text(
                    "👥 **Users**\n\nTidak ada pengguna.",
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]])
                )
                return
            
            # Pagination
            per_page = 5
            total_pages = (len(users) - 1) // per_page + 1
            start_idx = page * per_page
            end_idx = start_idx + per_page
            page_users = users[start_idx:end_idx]
            
            text = f"👥 **Users** (Page {page + 1}/{total_pages})\n\n"
            
            keyboard = []
            for user in page_users:
                # Status emoji
                if user["expired"] == "unlimited":
                    status = "🌟"
                else:
                    try:
                        expired_date = datetime.strptime(user["expired"], "%Y-%m-%d").date()
                        if datetime.now().date() > expired_date:
                            status = "❌"
                        else:
                            status = "✅"
                    except:
                        status = "⚠️"
                
                role_emoji = "🛠️" if user["role"] == "admin" else "👤"
                
                text += f"{status} {role_emoji} **{user['name']}** (`{user['user_id']}`)\n"
                text += f"   Expired: {user['expired']}\n\n"
                
                keyboard.append([InlineKeyboardButton(
                    f"{status} {user['name']}", 
                    callback_data=f"admin_user_{user['user_id']}"
                )])
            
            # Navigation buttons
            nav_buttons = []
            if page > 0:
                nav_buttons.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"admin_users_page_{page-1}"))
            if page < total_pages - 1:
                nav_buttons.append(InlineKeyboardButton("Next ➡️", callback_data=f"admin_users_page_{page+1}"))
            
            if nav_buttons:
                keyboard.append(nav_buttons)
            
            keyboard.append([InlineKeyboardButton("🔙 Back", callback_data="admin_panel")])
            
            await query.edit_message_text(
                text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.MARKDOWN
            )
            
        except Exception as e:
            logger.error(f"Error showing admin users: {e}")
            await query.edit_message_text(
                "❌ Error loading users list.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]])
            )

    async def show_admin_stats(self, query):
        """Show bot statistics."""
        try:
            users = await UserManager.get_all_users()
            total_users = len(users)
            active_users = 0
            expired_users = 0
            unlimited_users = 0
            admin_users = 0
            
            for user in users:
                if user["role"] == "admin":
                    admin_users += 1
                    
                if user["expired"] == "unlimited":
                    unlimited_users += 1
                    active_users += 1
                else:
                    try:
                        expired_date = datetime.strptime(user["expired"], "%Y-%m-%d").date()
                        if datetime.now().date() <= expired_date:
                            active_users += 1
                        else:
                            expired_users += 1
                    except:
                        expired_users += 1
            
            text = f"""📊 **Bot Statistics**

**Users:**
Total: {total_users}
Active: {active_users}
Expired: {expired_users}
Unlimited: {unlimited_users}
Admins: {admin_users}

**System:**
Sessions: {len(self.user_data)}
Files: {sum(len(files) for files in self.user_files.values())}
Database: {DATABASE_NAME} ✅"""
            
            keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]]
            
            await query.edit_message_text(
                text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.MARKDOWN
            )
            
        except Exception as e:
            logger.error(f"Error showing stats: {e}")
            await query.edit_message_text(
                "❌ Error loading statistics.",
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]])
            )

    async def start_add_user(self, query):
        """Start add user process."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"admin_action": "add_user", "step": "user_id"}
        
        text = """➕ **Add User**

Kirim data dengan format:
`user_id|name|expired|role`

**Contoh:**
```
123456789|John Doe|2025-12-31|user
987654321|Admin User|unlimited|admin
```

**Expired:** YYYY-MM-DD atau "unlimited"
**Role:** user atau admin"""
        
        keyboard = [[InlineKeyboardButton("🔙 Cancel", callback_data="admin_panel")]]
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_search_user(self, query):
        """Start search user process."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"admin_action": "search_user", "step": "query"}
        
        text = """🔍 **Search User**

Kirim User ID atau nama pengguna:

**Contoh:**
- `123456789` (User ID)
- `John Doe` (Nama)"""
        
        keyboard = [[InlineKeyboardButton("🔙 Cancel", callback_data="admin_panel")]]
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def handle_admin_user_action(self, query, data):
        """Handle admin user action."""
        try:
            user_id_str = data.split("_")[-1]
            target_user_id = int(user_id_str)
            
            user = await UserManager.get_user(target_user_id)
            if not user:
                await query.answer("User not found!", show_alert=True)
                return
            
            # Status check
            if user["expired"] == "unlimited":
                status = "🌟 Unlimited"
                days_remaining = "Unlimited"
            else:
                try:
                    expired_date = datetime.strptime(user["expired"], "%Y-%m-%d").date()
                    current_date = datetime.now().date()
                    if current_date > expired_date:
                        status = "❌ Expired"
                        days_remaining = f"Expired {(current_date - expired_date).days} days ago"
                    else:
                        days_remaining = (expired_date - current_date).days
                        status = f"✅ Active ({days_remaining} days)"
                except:
                    status = "⚠️ Invalid Date"
                    days_remaining = "Invalid"
            
            text = f"""👤 **User Details**

**Name:** {user['name']}
**ID:** `{user['user_id']}`
**Role:** {user['role'].title()} {"🛠️" if user['role'] == 'admin' else "👤"}
**Status:** {status}
**Expired:** {user['expired']}
**Created:** {user.get('created_at', 'Unknown')}"""
            
            keyboard = [
                [
                    InlineKeyboardButton("✏️ Edit", callback_data=f"admin_edit_{target_user_id}"),
                    InlineKeyboardButton("🗑️ Delete", callback_data=f"admin_delete_{target_user_id}")
                ],
                [InlineKeyboardButton("🔙 Back", callback_data="admin_users")]
            ]
            
            await query.edit_message_text(
                text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.MARKDOWN
            )
            
        except Exception as e:
            logger.error(f"Error handling admin user action: {e}")
            await query.answer("Error loading user details!", show_alert=True)

    async def handle_admin_edit_user(self, query, data):
        """Handle edit user."""
        try:
            user_id_str = data.split("_")[-1]
            target_user_id = int(user_id_str)
            
            admin_user_id = query.from_user.id
            self.user_data[admin_user_id] = {
                "admin_action": "edit_user", 
                "step": "edit_data",
                "target_user_id": target_user_id
            }
            
            user = await UserManager.get_user(target_user_id)
            if not user:
                await query.answer("User not found!", show_alert=True)
                return
            
            text = f"""✏️ **Edit User: {user['name']}**

Kirim data baru:
`name|expired|role`

**Data saat ini:**
- Name: {user['name']}
- Expired: {user['expired']}
- Role: {user['role']}

**Contoh:**
```
John Updated|2025-12-31|user
Jane Admin|unlimited|admin
```"""
            
            keyboard = [[InlineKeyboardButton("🔙 Cancel", callback_data=f"admin_user_{target_user_id}")]]
            
            await query.edit_message_text(
                text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.MARKDOWN
            )
            
        except Exception as e:
            logger.error(f"Error handling edit user: {e}")
            await query.answer("Error!", show_alert=True)

    async def handle_admin_delete_user(self, query, data):
        """Handle delete user confirmation."""
        try:
            user_id_str = data.split("_")[-1]
            target_user_id = int(user_id_str)
            
            user = await UserManager.get_user(target_user_id)
            if not user:
                await query.answer("User not found!", show_alert=True)
                return
            
            # Prevent self-deletion
            if target_user_id == query.from_user.id:
                await query.answer("You cannot delete yourself!", show_alert=True)
                return
            
            # Confirm deletion
            admin_user_id = query.from_user.id
            self.user_data[admin_user_id] = {
                "admin_action": "confirm_delete", 
                "target_user_id": target_user_id
            }
            
            text = f"""🗑️ **Delete User**

Yakin hapus user ini?

**Name:** {user['name']}
**ID:** `{user['user_id']}`
**Role:** {user['role']}

⚠️ **Tidak bisa dibatalkan!**"""
            
            keyboard = [
                [
                    InlineKeyboardButton("❌ Yes, Delete", callback_data=f"admin_confirm_delete_{target_user_id}"),
                    InlineKeyboardButton("✅ Cancel", callback_data=f"admin_user_{target_user_id}")
                ]
            ]
            
            await query.edit_message_text(
                text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.MARKDOWN
            )
            
        except Exception as e:
            logger.error(f"Error handling delete user: {e}")
            await query.answer("Error!", show_alert=True)

    async def show_account_info(self, query):
        """Show user account information."""
        user_id = query.from_user.id
        access_info = await check_user_access(user_id)
        
        if not access_info["authorized"]:
            await query.edit_message_text("❌ Akses tidak valid.")
            return
        
        user_info = access_info["user_info"]
        days_remaining = access_info["days_remaining"]
        is_unlimited = access_info.get("is_unlimited", False)
        is_admin = user_info.get("role") == "admin"
        
        keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
        
        # Status
        if is_unlimited:
            status = "🌟 Unlimited"
            expired_display = "Unlimited"
            days_display = "∞"
        else:
            expired_display = user_info['expired']
            days_display = f"{days_remaining} days"
            if days_remaining > 30:
                status = "🟢 Active"
            elif days_remaining > 7:
                status = "🟡 Warning"
            else:
                status = "🔴 Critical"
        
        text = f"""👤 **Account Info**

**Name:** {user_info['name']}
**Role:** {user_info['role'].title()} {"🛠️" if user_info['role'] == 'admin' else "👤"}
**ID:** `{user_id}`
**Status:** {status}
**Expired:** {expired_display}
**Days Left:** {days_display}

**Features:**
✅ TXT to VCF Converter
✅ VCF Splitter & Merger  
✅ VCF to TXT Converter
✅ WhatsApp Links Filter
✅ Multiple Files Support
{"✅ Admin Panel Access" if user_info['role'] == 'admin' else ""}

**Session:** {len(self.user_files.get(user_id, []))} files active"""
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def show_main_menu(self, query, is_admin=False):
        """Show main menu."""
        welcome_text = """🔧 **VCF Tools Bot**

Pilih fitur yang ingin digunakan:"""
        
        await query.edit_message_text(
            welcome_text,
            reply_markup=self.get_main_menu(is_admin),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_txt_to_vcf(self, query):
        """Start TXT to VCF conversion process."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"mode": "txt_to_vcf", "step": "input"}
        self.user_files[user_id] = []
        
        keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
        
        text = """📝 **TXT to VCF**

Kirim file TXT atau tulis nomor langsung:

**Format:**
- Satu nomor per baris
- Bisa dengan/tanpa kode negara
- Support nama kontak khusus

**Contoh:**
```
ADMIN=John Doe
+628123456789
NAVY=Water Army
628987654321
08123456789
```

**Multiple files:** Kirim beberapa file, lalu ketik "done\""""
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_split_vcf(self, query):
        """Start Split VCF process with multiple file support."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"mode": "split_vcf", "step": "input"}
        self.user_files[user_id] = []
        
        keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
        
        text = """✂️ **Split VCF**

Kirim file VCF yang ingin dibagi:

**Single File:** Kirim 1 file VCF
**Multiple Files:** Kirim beberapa file, lalu ketik "done"

Parameter yang akan diminta:
- Jumlah kontak per file
- Nomor awal file  
- Spasi pada nama file (opsional)"""
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_merge_vcf(self, query):
        """Start Merge VCF process."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"mode": "merge_vcf", "step": "input"}
        self.user_files[user_id] = []
        
        keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
        
        text = """🔗 **Merge VCF**

Kirim beberapa file VCF untuk digabungkan:

1. Kirim file VCF satu per satu
2. Ketik "done" setelah selesai
3. File akan digabung otomatis"""
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_vcf_to_txt(self, query):
        """Start VCF to TXT process."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"mode": "vcf_to_txt", "step": "input"}
        self.user_files[user_id] = []
        
        keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
        
        text = """📄 **VCF to TXT**

Kirim file VCF untuk ekstrak nomor:

Bot akan mengekstrak semua nomor dari VCF dan simpan dalam format TXT.

**Multiple files:** Kirim beberapa file, lalu ketik "done\""""
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def start_whatsapp_links(self, query):
        """Start WhatsApp links extraction."""
        user_id = query.from_user.id
        self.user_data[user_id] = {"mode": "whatsapp_links", "step": "input", "whatsapp_links": []}
        
        keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
        
        text = """📞 **WhatsApp Links**

Kirim link grup WhatsApp atau file TXT:

**Format:**
```
https://chat.whatsapp.com/xxxxxxx
https://chat.whatsapp.com/yyyyyyy
```

**Multiple input:** 
- Kirim beberapa chat terpisah
- Kirim beberapa file TXT
- Ketik "done" untuk proses final
- Auto remove duplicates"""
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def show_help(self, query):
        """Show help information."""
        keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
        
        text = """ℹ️ **Help**

**📝 TXT to VCF**
- Konversi nomor ke format VCF
- Support multiple files
- Custom nama kontak
- Parameter: country, split, files, start, name

**✂️ Split VCF**
- Bagi file VCF besar
- Multiple files support
- Atur jumlah kontak per file

**🔗 Merge VCF**
- Gabungkan beberapa VCF

**📄 VCF to TXT**
- Ekstrak nomor dari VCF

**📞 WhatsApp Links**
- Filter link grup valid
- Support multiple chat/files
- Auto remove duplicates

**Parameter TXT to VCF:**
```
MyFile split=100 country=62 name=Customer
MyFile files=5 country=62 name=Customer
```

**Split Methods:**
• `split=100` - 100 kontak per file
• `files=5` - Bagi menjadi 5 file

**Format nama file:**
- `(21) mantap` → `21 mantap.vcf`
- `mantap (21)` → `mantap 21.vcf`

**Contact Admin:** @your_admin_username"""
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle text messages and documents."""
        # Check authorization first
        if not await self.check_authorization(update):
            return
            
        user_id = update.effective_user.id
        
        if user_id not in self.user_data:
            access_info = await check_user_access(user_id)
            is_admin = access_info.get("user_info", {}).get("role") == "admin"
            await update.message.reply_text(
                "Silakan mulai dengan /start",
                reply_markup=self.get_main_menu(is_admin)
            )
            return
        
        if update.message.text:
            await self.handle_text(update, context)

    async def handle_document(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle document uploads."""
        # Check authorization first
        if not await self.check_authorization(update):
            return
            
        user_id = update.effective_user.id
        document = update.message.document
        
        if user_id not in self.user_data:
            access_info = await check_user_access(user_id)
            is_admin = access_info.get("user_info", {}).get("role") == "admin"
            await update.message.reply_text(
                "Silakan mulai dengan /start",
                reply_markup=self.get_main_menu(is_admin)
            )
            return
        
        if document.file_size > 20 * 1024 * 1024:  # 20MB limit
            await update.message.reply_text("❌ File maksimal 20MB.")
            return
        
        try:
            # Download file
            file = await context.bot.get_file(document.file_id)
            file_content = await file.download_as_bytearray()
            
            user_mode = self.user_data[user_id].get("mode")
            
            if user_mode == "txt_to_vcf":
                await self.add_file_for_processing(update, file_content, document.file_name, "TXT")
            elif user_mode == "split_vcf":
                await self.add_file_for_processing(update, file_content, document.file_name, "VCF untuk split")
            elif user_mode in ["merge_vcf", "vcf_to_txt"]:
                file_type = "VCF untuk merge" if user_mode == "merge_vcf" else "VCF untuk konversi"
                await self.add_file_for_processing(update, file_content, document.file_name, file_type)
            elif user_mode == "whatsapp_links":
                await self.add_whatsapp_links_file(update, file_content, document.file_name)
        except Exception as e:
            logger.error(f"Error handling document: {str(e)}")
            await update.message.reply_text(f"❌ Error: {str(e)}")

    async def add_file_for_processing(self, update, file_content, filename, file_type):
        """Generic method to add files for processing."""
        user_id = update.effective_user.id
        
        if user_id not in self.user_files:
            self.user_files[user_id] = []
        
        try:
            # Convert bytearray to bytes if needed
            if isinstance(file_content, bytearray):
                file_content = bytes(file_content)
            
            # Validate file type
            if "TXT" in file_type:
                text_content = VCFTools.normalize_content(file_content)
            elif "VCF" in file_type:
                test_content = VCFTools.normalize_content(file_content)
                if "BEGIN:VCARD" not in test_content and "TEL:" not in test_content:
                    await update.message.reply_text(f"⚠️ {self.escape_markdown(filename)} mungkin bukan VCF valid.")
            
            self.user_files[user_id].append((filename, file_content))
            
            # Escape filename for safe markdown display
            safe_filename = self.escape_markdown(filename)
            
            await update.message.reply_text(
                f"✅ **{safe_filename}** ditambahkan\n"
                f"📁 Total: **{len(self.user_files[user_id])}** file\n\n"
                "Kirim file lain atau ketik **'done'** untuk proses",
                parse_mode=ParseMode.MARKDOWN
            )
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
            logger.error(f"Error in add_file_for_processing: {str(e)}")

    async def add_whatsapp_links_file(self, update, file_content, filename):
        """Add WhatsApp links file for processing."""
        user_id = update.effective_user.id
        
        try:
            text_content = VCFTools.normalize_content(file_content)
            
            # Extract links from file
            valid_links = []
            for line in text_content.splitlines():
                line = line.strip()
                if line and line.startswith("https://chat.whatsapp.com/"):
                    valid_links.append(line)
            
            if not valid_links:
                safe_filename = self.escape_markdown(filename)
                await update.message.reply_text(f"❌ Tidak ada link WhatsApp valid di file {safe_filename}.")
                return
            
            # Add to accumulated links
            if "whatsapp_links" not in self.user_data[user_id]:
                self.user_data[user_id]["whatsapp_links"] = []
            
            self.user_data[user_id]["whatsapp_links"].extend(valid_links)
            
            safe_filename = self.escape_markdown(filename)
            total_links = len(self.user_data[user_id]["whatsapp_links"])
            
            await update.message.reply_text(
                f"✅ **{safe_filename}** diproses\n"
                f"📊 File ini: {len(valid_links)} link\n"
                f"📊 Total: {total_links} link\n\n"
                "Kirim file/link lain atau ketik **'done'** untuk proses final",
                parse_mode=ParseMode.MARKDOWN
            )
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
            logger.error(f"Error in add_whatsapp_links_file: {str(e)}")

    async def handle_text(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Handle text messages."""
        user_id = update.effective_user.id
        text = update.message.text.strip()
        
        user_mode = self.user_data[user_id].get("mode")
        user_step = self.user_data[user_id].get("step")
        admin_action = self.user_data[user_id].get("admin_action")
        
        # Handle admin actions
        if admin_action:
            await self.handle_admin_text(update, text, admin_action)
            return
        
        if text.lower() in ["done", "selesai"]:
            if user_mode == "txt_to_vcf":
                await self.process_txt_to_vcf_from_files(update)
            elif user_mode == "split_vcf":
                await self.ask_split_parameters_for_multiple_files(update)
            elif user_mode == "merge_vcf":
                await self.process_merge_vcf(update)
            elif user_mode == "vcf_to_txt":
                await self.process_vcf_to_txt(update)
            elif user_mode == "whatsapp_links":
                await self.process_whatsapp_links_final(update)
        elif user_mode == "txt_to_vcf" and user_step == "input":
            await self.process_txt_to_vcf_text(update, text)
        elif user_mode == "txt_to_vcf" and user_step == "vcf_params":
            await self.process_vcf_parameters(update, text)
        elif user_mode == "whatsapp_links":
            await self.process_whatsapp_links_text(update, text)
        elif user_mode == "split_vcf" and user_step == "split_size":
            await self.process_split_parameters_multiple(update, text)

    async def handle_admin_text(self, update, text, admin_action):
        """Handle admin text inputs."""
        user_id = update.effective_user.id
        
        try:
            if admin_action == "add_user":
                await self.process_admin_add_user(update, text)
            elif admin_action == "search_user":
                await self.process_admin_search_user(update, text)
            elif admin_action == "edit_user":
                await self.process_admin_edit_user(update, text)
            elif admin_action == "confirm_delete":
                await update.message.reply_text("❌ Gunakan tombol untuk konfirmasi hapus.")
        except Exception as e:
            logger.error(f"Error handling admin text: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")

    async def process_admin_add_user(self, update, text):
        """Process add user data."""
        try:
            parts = text.split("|")
            if len(parts) != 4:
                await update.message.reply_text(
                    "❌ Format: `user_id|name|expired|role`",
                    parse_mode=ParseMode.MARKDOWN
                )
                return
            
            user_id_str, name, expired, role = [part.strip() for part in parts]
            
            # Validate
            try:
                new_user_id = int(user_id_str)
            except ValueError:
                await update.message.reply_text("❌ User ID harus angka.")
                return
            
            if role.lower() not in ["user", "admin"]:
                await update.message.reply_text("❌ Role: 'user' atau 'admin'.")
                return
            
            if expired.lower() != "unlimited":
                try:
                    datetime.strptime(expired, "%Y-%m-%d")
                except ValueError:
                    await update.message.reply_text("❌ Format tanggal: YYYY-MM-DD.")
                    return
            
            # Check existing
            existing_user = await UserManager.get_user(new_user_id)
            if existing_user:
                await update.message.reply_text(f"❌ User {new_user_id} sudah ada.")
                return
            
            # Create user
            user_data = {
                "user_id": new_user_id,
                "name": name,
                "expired": expired.lower() if expired.lower() == "unlimited" else expired,
                "role": role.lower()
            }
            
            success = await UserManager.create_user(user_data)
            
            if success:
                access_info = await check_user_access(update.effective_user.id)
                is_admin = access_info.get("user_info", {}).get("role") == "admin"
                
                await update.message.reply_text(
                    f"✅ **User berhasil ditambahkan**\n\n"
                    f"**Name:** {name}\n"
                    f"**ID:** `{new_user_id}`\n"
                    f"**Expired:** {expired}\n"
                    f"**Role:** {role}",
                    reply_markup=self.get_continue_menu(is_admin),
                    parse_mode=ParseMode.MARKDOWN
                )
            else:
                await update.message.reply_text("❌ Gagal menambahkan user.")
            
            # Reset
            self.user_data[update.effective_user.id] = {}
            
        except Exception as e:
            logger.error(f"Error processing add user: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")

    async def process_admin_search_user(self, update, text):
        """Process search user query."""
        try:
            query_text = text.strip()
            users = []
            
            # Search by ID
            if query_text.isdigit():
                user = await UserManager.get_user(int(query_text))
                if user:
                    users.append(user)
            
            # Search by name
            if not users:
                all_users = await UserManager.get_all_users()
                users = [user for user in all_users if query_text.lower() in user['name'].lower()]
            
            if not users:
                access_info = await check_user_access(update.effective_user.id)
                is_admin = access_info.get("user_info", {}).get("role") == "admin"
                
                await update.message.reply_text(
                    f"❌ User '{query_text}' tidak ditemukan.",
                    reply_markup=self.get_continue_menu(is_admin)
                )
                self.user_data[update.effective_user.id] = {}
                return
            
            # Show results
            if len(users) == 1:
                user = users[0]
                # Status
                if user["expired"] == "unlimited":
                    status = "🌟 Unlimited"
                else:
                    try:
                        expired_date = datetime.strptime(user["expired"], "%Y-%m-%d").date()
                        current_date = datetime.now().date()
                        if current_date > expired_date:
                            status = "❌ Expired"
                        else:
                            days_remaining = (expired_date - current_date).days
                            status = f"✅ Active ({days_remaining} days)"
                    except:
                        status = "⚠️ Invalid Date"
                
                text = f"""🔍 **Search Result**

**Name:** {user['name']}
**ID:** `{user['user_id']}`
**Role:** {user['role'].title()} {"🛠️" if user['role'] == 'admin' else "👤"}
**Status:** {status}
**Expired:** {user['expired']}"""
                
                keyboard = [
                    [
                        InlineKeyboardButton("✏️ Edit", callback_data=f"admin_edit_{user['user_id']}"),
                        InlineKeyboardButton("🗑️ Delete", callback_data=f"admin_delete_{user['user_id']}")
                    ],
                    [InlineKeyboardButton("🔙 Back", callback_data="admin_panel")]
                ]
                
                await update.message.reply_text(
                    text,
                    reply_markup=InlineKeyboardMarkup(keyboard),
                    parse_mode=ParseMode.MARKDOWN
                )
            else:
                # Multiple results
                text = f"🔍 **Search Results** ({len(users)})\n\n"
                keyboard = []
                
                for user in users[:10]:  # Limit 10
                    # Status emoji
                    if user["expired"] == "unlimited":
                        status_emoji = "🌟"
                    else:
                        try:
                            expired_date = datetime.strptime(user["expired"], "%Y-%m-%d").date()
                            if datetime.now().date() > expired_date:
                                status_emoji = "❌"
                            else:
                                status_emoji = "✅"
                        except:
                            status_emoji = "⚠️"
                    
                    role_emoji = "🛠️" if user["role"] == "admin" else "👤"
                    text += f"{status_emoji} {role_emoji} **{user['name']}** (`{user['user_id']}`)\n"
                    
                    keyboard.append([InlineKeyboardButton(
                        f"{status_emoji} {user['name']}", 
                        callback_data=f"admin_user_{user['user_id']}"
                    )])
                
                if len(users) > 10:
                    text += f"\n... dan {len(users) - 10} lainnya"
                
                keyboard.append([InlineKeyboardButton("🔙 Back", callback_data="admin_panel")])
                
                await update.message.reply_text(
                    text,
                    reply_markup=InlineKeyboardMarkup(keyboard),
                    parse_mode=ParseMode.MARKDOWN
                )
            
            # Reset
            self.user_data[update.effective_user.id] = {}
            
        except Exception as e:
            logger.error(f"Error processing search user: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")

    async def process_admin_edit_user(self, update, text):
        """Process edit user data."""
        try:
            parts = text.split("|")
            if len(parts) != 3:
                await update.message.reply_text(
                    "❌ Format: `name|expired|role`",
                    parse_mode=ParseMode.MARKDOWN
                )
                return
            
            name, expired, role = [part.strip() for part in parts]
            target_user_id = self.user_data[update.effective_user.id].get("target_user_id")
            
            if not target_user_id:
                await update.message.reply_text("❌ Target user tidak ditemukan.")
                return
            
            # Validate
            if role.lower() not in ["user", "admin"]:
                await update.message.reply_text("❌ Role: 'user' atau 'admin'.")
                return
            
            if expired.lower() != "unlimited":
                try:
                    datetime.strptime(expired, "%Y-%m-%d")
                except ValueError:
                    await update.message.reply_text("❌ Format tanggal: YYYY-MM-DD.")
                    return
            
            # Update
            update_data = {
                "name": name,
                "expired": expired.lower() if expired.lower() == "unlimited" else expired,
                "role": role.lower()
            }
            
            success = await UserManager.update_user(target_user_id, update_data)
            
            if success:
                access_info = await check_user_access(update.effective_user.id)
                is_admin = access_info.get("user_info", {}).get("role") == "admin"
                
                await update.message.reply_text(
                    f"✅ **User berhasil diupdate**\n\n"
                    f"**Name:** {name}\n"
                    f"**ID:** `{target_user_id}`\n"
                    f"**Expired:** {expired}\n"
                    f"**Role:** {role}",
                    reply_markup=self.get_continue_menu(is_admin),
                    parse_mode=ParseMode.MARKDOWN
                )
            else:
                await update.message.reply_text("❌ Gagal update user.")
            
            # Reset
            self.user_data[update.effective_user.id] = {}
            
        except Exception as e:
            logger.error(f"Error processing edit user: {e}")
            await update.message.reply_text(f"❌ Error: {str(e)}")

    async def ask_split_parameters_for_multiple_files(self, update):
        """Ask for split parameters when multiple VCF files are ready."""
        user_id = update.effective_user.id
        
        if user_id not in self.user_files or not self.user_files[user_id]:
            await update.message.reply_text("❌ Tidak ada file VCF.")
            return
        
        file_count = len(self.user_files[user_id])
        self.user_data[user_id]["step"] = "split_size"
        
        await update.message.reply_text(
            f"✅ {file_count} file VCF siap diproses\n\n"
            "Kirim parameter split:\n"
            "`jumlah_per_file nomor_awal [spasi]`\n\n"
            "Contoh:\n"
            "• `100 1` - 100 kontak/file, mulai nomor 1\n"
            "• `50 1 spasi` - dengan spasi di nama file"
        )

    async def process_split_parameters_multiple(self, update, text):
        """Process split parameters for multiple files."""
        user_id = update.effective_user.id
        
        try:
            parts = text.strip().split()
            
            if len(parts) < 2:
                await update.message.reply_text("❌ Format: `jumlah_per_file nomor_awal [spasi]`")
                return
            
            split_size = int(parts[0])
            start_number = int(parts[1])
            add_space = len(parts) > 2 and parts[2].lower() == "spasi"
            
            if split_size <= 0 or start_number < 1:
                await update.message.reply_text("❌ Parameter harus > 0.")
                return
            
            vcf_files_data = self.user_files[user_id]
            total_split_files = 0
            
            # Process each file
            for original_filename, vcf_content in vcf_files_data:
                try:
                    base_filename = original_filename[:-4] if original_filename.endswith('.vcf') else original_filename
                    vcf_files = VCFTools.split_vcf(vcf_content, split_size, start_number, add_space, base_filename)
                    
                    if vcf_files:
                        # Escape filename for safe display
                        safe_filename = self.escape_markdown(original_filename)
                        await update.message.reply_text(f"📁 {safe_filename} → {len(vcf_files)} file")
                        
                        for filename, content in vcf_files:
                            await update.message.reply_document(
                                document=io.BytesIO(content),
                                filename=filename
                            )
                        
                        total_split_files += len(vcf_files)
                    
                except Exception as e:
                    await update.message.reply_text(f"❌ Error {original_filename}: {str(e)}")
                    logger.error(f"Error splitting {original_filename}: {str(e)}")
            
            # Summary with continue menu
            access_info = await check_user_access(user_id)
            is_admin = access_info.get("user_info", {}).get("role") == "admin"
            
            await update.message.reply_text(
                f"✅ **Split Complete**\n"
                f"📁 Input: {len(vcf_files_data)} file\n"
                f"📄 Output: {total_split_files} file\n"
                f"🔧 {split_size} kontak/file, mulai nomor {start_number}",
                reply_markup=self.get_continue_menu(is_admin),
                parse_mode=ParseMode.MARKDOWN
            )
            
            # Reset
            self.user_data[user_id] = {}
            self.user_files[user_id] = []
            
        except ValueError:
            await update.message.reply_text("❌ Parameter harus angka.")
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
            logger.error(f"Error in process_split_parameters_multiple: {str(e)}")

    async def process_txt_to_vcf_from_files(self, update):
        """Process TXT to VCF from multiple files."""
        user_id = update.effective_user.id
        
        if user_id not in self.user_files or not self.user_files[user_id]:
            await update.message.reply_text("❌ Tidak ada file TXT.")
            return
        
        try:
            # Merge files
            txt_contents = [content for _, content in self.user_files[user_id]]
            merged_content = VCFTools.merge_txt_files_for_vcf(txt_contents)
            
            await self.process_txt_to_vcf_content(update, merged_content, from_files=True)
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
            logger.error(f"Error in process_txt_to_vcf_from_files: {str(e)}")

    async def process_txt_to_vcf_text(self, update, text_content):
        """Process text input for VCF conversion."""
        await self.process_txt_to_vcf_content(update, text_content)

    async def process_txt_to_vcf_content(self, update, text_content, from_files=False):
        """Process content for TXT to VCF conversion."""
        user_id = update.effective_user.id
        
        # Parse numbers
        numbers = []
        current_name = "CTC"
        
        for line in text_content.splitlines():
            line = line.strip()
            if not line:
                continue
                
            # Name assignments
            if "=" in line:
                keyword, custom_name = map(str.strip, line.split("=", 1))
                if keyword.upper() in {"ADMIN", "NAVY", "MEMBER", "管理", "水军", "管理员", "客户资料"}:
                    current_name = custom_name
                continue
            elif line.upper() in ["ADMIN", "NAVY", "MEMBER", "管理", "水军", "管理员", "客户资料"]:
                current_name = line.upper()
                if current_name in ["管理", "管理员"]:
                    current_name = "ADMIN"
                elif current_name == "水军":
                    current_name = "NAVY"
                elif current_name in ["客户资料"]:
                    current_name = "CTC"
                continue
            
            # Extract phone
            phone_match = re.search(r'\b(\+?(?:\d[\s\-]*){10,})\b', line)
            if phone_match:
                phone_number = re.sub(r'[^\d+]', '', phone_match.group(1))
                numbers.append((current_name, phone_number))
        
        if not numbers:
            await update.message.reply_text("❌ Tidak ada nomor valid.")
            return
        
        # File info
        file_info = ""
        if from_files:
            file_count = len(self.user_files[user_id])
            file_info = f"\n📁 **{file_count} file digabungkan**"
        
        # Ask processing method
        keyboard = [
            [InlineKeyboardButton("🔄 Proses Langsung", callback_data="process_vcf_simple")],
            [InlineKeyboardButton("⚙️ Atur Parameter", callback_data="process_vcf_advanced")],
            [InlineKeyboardButton("🔙 Back", callback_data="main_menu")]
        ]
        
        self.user_data[user_id]["numbers"] = numbers
        
        await update.message.reply_text(
            f"✅ **{len(numbers)} nomor** ditemukan{file_info}\n\n"
            "Pilih cara pemrosesan:",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

    async def process_merge_vcf(self, update):
        """Process VCF file merging."""
        user_id = update.effective_user.id
        
        if user_id not in self.user_files or not self.user_files[user_id]:
            await update.message.reply_text("❌ Tidak ada file VCF.")
            return
        
        try:
            vcf_contents = [content for _, content in self.user_files[user_id]]
            merged_content = VCFTools.merge_vcf_files(vcf_contents, "merged.vcf")
            
            await update.message.reply_text(f"✅ {len(self.user_files[user_id])} file VCF berhasil digabungkan.")
            
            await update.message.reply_document(
                document=io.BytesIO(merged_content),
                filename="merged.vcf"
            )
            
            # Continue menu
            access_info = await check_user_access(user_id)
            is_admin = access_info.get("user_info", {}).get("role") == "admin"
            
            await update.message.reply_text(
                "🎉 **Merge selesai!** File VCF berhasil digabungkan.",
                reply_markup=self.get_continue_menu(is_admin)
            )
            
            # Reset
            self.user_files[user_id] = []
            self.user_data[user_id] = {}
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
            logger.error(f"Error in process_merge_vcf: {str(e)}")

    async def process_vcf_to_txt(self, update):
        """Process VCF to TXT conversion."""
        user_id = update.effective_user.id
        
        if user_id not in self.user_files or not self.user_files[user_id]:
            await update.message.reply_text("❌ Tidak ada file VCF.")
            return
        
        try:
            vcf_contents = [content for _, content in self.user_files[user_id]]
            txt_content = VCFTools.vcf_to_txt(vcf_contents)
            
            # Count numbers
            phone_count = len([line for line in txt_content.decode('utf-8').splitlines() if line.strip()])
            
            await update.message.reply_text(f"✅ {len(self.user_files[user_id])} file VCF → {phone_count} nomor")
            
            await update.message.reply_document(
                document=io.BytesIO(txt_content),
                filename=f"{phone_count} ctc.txt"
            )
            
            # Continue menu
            access_info = await check_user_access(user_id)
            is_admin = access_info.get("user_info", {}).get("role") == "admin"
            
            await update.message.reply_text(
                f"🎉 **Konversi selesai!** {phone_count} nomor berhasil diekstrak.",
                reply_markup=self.get_continue_menu(is_admin)
            )
            
            # Reset
            self.user_files[user_id] = []
            self.user_data[user_id] = {}
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
            logger.error(f"Error in process_vcf_to_txt: {str(e)}")

    async def process_whatsapp_links_text(self, update, text_content):
        """Process WhatsApp links from text and accumulate."""
        user_id = update.effective_user.id
        
        try:
            # Extract links from current message
            valid_links = []
            for line in text_content.splitlines():
                line = line.strip()
                if line and line.startswith("https://chat.whatsapp.com/"):
                    valid_links.append(line)
            
            # Add to accumulated links
            if "whatsapp_links" not in self.user_data[user_id]:
                self.user_data[user_id]["whatsapp_links"] = []
            
            self.user_data[user_id]["whatsapp_links"].extend(valid_links)
            
            total_links = len(self.user_data[user_id]["whatsapp_links"])
            current_links = len(valid_links)
            
            if current_links > 0:
                await update.message.reply_text(
                    f"✅ {current_links} link ditambahkan\n"
                    f"📊 Total: {total_links} link\n\n"
                    "Kirim link lain atau ketik **'done'** untuk proses",
                    parse_mode=ParseMode.MARKDOWN
                )
            else:
                await update.message.reply_text(
                    f"⚠️ Tidak ada link valid di pesan ini\n"
                    f"📊 Total: {total_links} link\n\n"
                    "Kirim link yang valid atau ketik **'done'** untuk proses",
                    parse_mode=ParseMode.MARKDOWN
                )
                
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
            logger.error(f"Error in process_whatsapp_links_text: {str(e)}")

    async def process_whatsapp_links_final(self, update):
        """Process final WhatsApp links and send file."""
        user_id = update.effective_user.id
        
        try:
            all_links = self.user_data[user_id].get("whatsapp_links", [])
            
            if not all_links:
                await update.message.reply_text("❌ Tidak ada link WhatsApp yang dikumpulkan.")
                return
            
            # Remove duplicates while preserving order
            unique_links = []
            seen = set()
            for link in all_links:
                if link not in seen:
                    unique_links.append(link)
                    seen.add(link)
            
            # Create content
            result_content = '\n'.join(unique_links).encode('utf-8')
            
            await update.message.reply_text(
                f"✅ **Proses selesai**\n"
                f"📊 Total: {len(all_links)} link\n"
                f"🔄 Unique: {len(unique_links)} link"
            )
            
            await update.message.reply_document(
                document=io.BytesIO(result_content),
                filename=f"whatsapp_links_{len(unique_links)}.txt"
            )
            
            # Continue menu
            access_info = await check_user_access(user_id)
            is_admin = access_info.get("user_info", {}).get("role") == "admin"
            
            await update.message.reply_text(
                f"🎉 **Filter selesai!** {len(unique_links)} link unik berhasil difilter.",
                reply_markup=self.get_continue_menu(is_admin)
            )
            
            # Reset
            self.user_data[user_id] = {}
            
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
            logger.error(f"Error in process_whatsapp_links_final: {str(e)}")

    async def process_vcf_simple(self, query):
        """Process VCF with simple settings."""
        user_id = query.from_user.id
        numbers = self.user_data[user_id].get("numbers", [])
        
        if not numbers:
            await query.edit_message_text("❌ Tidak ada nomor.")
            return
        
        try:
            vcf_files = VCFTools.txt_to_vcf(numbers, "contacts.vcf")
            
            await query.edit_message_text(f"✅ {len(numbers)} kontak berhasil dibuat.")
            
            for filename, content in vcf_files:
                await query.message.reply_document(
                    document=io.BytesIO(content),
                    filename=filename
                )
            
            # Continue menu
            access_info = await check_user_access(user_id)
            is_admin = access_info.get("user_info", {}).get("role") == "admin"
            
            await query.message.reply_text(
                f"🎉 **Konversi selesai!** {len(numbers)} kontak berhasil dibuat dalam format VCF.",
                reply_markup=self.get_continue_menu(is_admin)
            )
            
            # Reset
            self.user_data[user_id] = {}
            if user_id in self.user_files:
                self.user_files[user_id] = []
            
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {str(e)}")
            logger.error(f"Error in process_vcf_simple: {str(e)}")

    async def ask_vcf_parameters(self, query):
        """Ask for VCF parameters."""
        user_id = query.from_user.id
        self.user_data[user_id]["step"] = "vcf_params"
        
        text = """⚙️ **Parameter VCF**

**Format lengkap:**
`NamaFile country=62 split=100 start=1 name=Template`
`NamaFile country=62 files=5 start=1 name=Template`

**Parameter:**
• `country=XX` - Kode negara
• `split=XXX` - Kontak per file  
• `files=XXX` - Jumlah file yang diinginkan
• `start=X` - Nomor awal kontak
• `name=Template` - Nama kontak custom

**Contoh:**
```
MyContacts split=150 name=Customer
Business files=5 country=62 name=Client ABC
(5) Premium country=62 files=3 name=VIP
```

**Template nama:**
• `Customer {counter}` → Customer 001, 002
• `Client {number}` → Client 1, 2

**Split Methods:**
• `split=100` - 100 kontak per file (prioritas)
• `files=5` - Bagi menjadi 5 file"""
        
        keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
        
        await query.edit_message_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.MARKDOWN
        )

    async def process_vcf_parameters(self, update, text):
        """Process VCF parameters from user input."""
        user_id = update.effective_user.id
        numbers = self.user_data[user_id].get("numbers", [])
        
        if not numbers:
            await update.message.reply_text("❌ Tidak ada nomor.")
            return
        
        try:
            # Parse parameters
            import re
            
            param_pattern = r'(\w+)=([^=]+?)(?=\s+\w+=|$)'
            param_matches = re.findall(param_pattern, text)
            
            # Remove parameters to get filename
            filename_text = text
            for key, value in param_matches:
                filename_text = re.sub(rf'{key}={re.escape(value.strip())}', '', filename_text)
            
            filename = re.sub(r'\s+', ' ', filename_text.strip())
            
            if not filename:
                await update.message.reply_text("❌ Nama file required.")
                return
            
            # Parse params
            country_code = None
            split_size = None
            split_files = None
            start_counter = 1
            contact_name_template = None
            
            for key, value in param_matches:
                key = key.lower().strip()
                value = value.strip()
                
                if key == 'country' and value.isdigit():
                    country_code = value
                elif key == 'split' and value.isdigit():
                    split_size = int(value)
                elif key == 'files' and value.isdigit():
                    split_files = int(value)
                elif key == 'start' and value.isdigit():
                    start_counter = int(value)
                elif key == 'name' and value:
                    if '{counter}' not in value and '{number}' not in value:
                        contact_name_template = f"{value} {{counter}}"
                    else:
                        contact_name_template = value
                else:
                    await update.message.reply_text(f"❌ Parameter invalid: {key}={value}")
                    return
            
            # Fallback: old format for backward compatibility
            if not param_matches:
                params = text.strip().split()
                
                if len(params) < 1:
                    await update.message.reply_text("❌ Minimal nama file.")
                    return
                
                filename_parts = []
                param_start_idx = len(params)
                
                for i, param in enumerate(params):
                    if param.isdigit() and i > 0:
                        param_start_idx = i
                        break
                    filename_parts.append(param)
                
                filename = ' '.join(filename_parts)
                numeric_params = [p for p in params[param_start_idx:] if p.isdigit()]
                
                if len(numeric_params) >= 1:
                    first_num = int(numeric_params[0])
                    if first_num <= 999 and len(numeric_params) == 1:
                        if first_num < 100:
                            country_code = numeric_params[0]
                        else:
                            split_size = first_num
                    elif len(numeric_params) >= 2:
                        country_code = numeric_params[0]
                        split_size = int(numeric_params[1])
                        if len(numeric_params) >= 3:
                            start_counter = int(numeric_params[2])
                    else:
                        split_size = first_num
            
            # Validate
            if split_size and split_size <= 0:
                await update.message.reply_text("❌ Split size > 0.")
                return
            
            if split_files and split_files <= 0:
                await update.message.reply_text("❌ Files count > 0.")
                return
            
            if start_counter <= 0:
                await update.message.reply_text("❌ Start number > 0.")
                return
            
            # Validate split parameters conflict
            if split_size and split_files:
                await update.message.reply_text("❌ Gunakan 'split' ATAU 'files', bukan keduanya.")
                return
            
            # Create VCF
            vcf_files = VCFTools.txt_to_vcf(
                numbers, 
                f"{filename}.vcf", 
                split_size=split_size,
                split_files=split_files,
                country_code=country_code, 
                start_counter=start_counter,
                contact_name_template=contact_name_template
            )
            
            # Info
            info_parts = []
            if country_code:
                info_parts.append(f"Country: +{country_code}")
            if split_size:
                info_parts.append(f"Split: {split_size}/file")
            elif split_files:
                contacts_per_file = math.ceil(len(numbers) / split_files)
                info_parts.append(f"Files: {split_files} (~{contacts_per_file}/file)")
            if start_counter != 1:
                info_parts.append(f"Start: {start_counter}")
            if contact_name_template:
                info_parts.append(f"Name: {contact_name_template}")
            
            info_text = f"\n{' | '.join(info_parts)}" if info_parts else ""
            
            await update.message.reply_text(
                f"✅ {len(vcf_files)} file VCF dengan {len(numbers)} kontak{info_text}"
            )
            
            for filename, content in vcf_files:
                await update.message.reply_document(
                    document=io.BytesIO(content),
                    filename=filename
                )
            
            # Continue menu
            access_info = await check_user_access(user_id)
            is_admin = access_info.get("user_info", {}).get("role") == "admin"
            
            await update.message.reply_text(
                f"🎉 **Konversi selesai!** {len(numbers)} kontak berhasil dibuat dengan parameter custom.",
                reply_markup=self.get_continue_menu(is_admin)
            )
            
            # Reset
            self.user_data[user_id] = {}
            if user_id in self.user_files:
                self.user_files[user_id] = []
            
        except ValueError as e:
            await update.message.reply_text(f"❌ Parameter error: {str(e)}")
        except Exception as e:
            await update.message.reply_text(f"❌ Error: {str(e)}")
            logger.error(f"Error processing VCF parameters: {str(e)}")


# Error handler function
async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle errors."""
    logger.error(f"Exception while handling an update: {context.error}")
    
    if update and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "❌ Terjadi kesalahan. Ketik /start untuk mulai lagi."
            )
        except Exception:
            pass


async def main():
    """Main function to run the bot."""
    # Initialize MongoDB
    mongodb_connected = await init_mongodb()
    if not mongodb_connected:
        print("❌ Failed to connect to MongoDB. Exiting...")
        return
    
    # Create bot instance
    bot = VCFTelegramBot()
    
    # Create application
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Initialize the application
    await application.initialize()
    
    # Add handlers
    application.add_handler(CommandHandler("start", bot.start))
    application.add_handler(CallbackQueryHandler(bot.button_handler))
    
    # Separate message handlers
    application.add_handler(MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        bot.handle_message
    ))
    
    application.add_handler(MessageHandler(
        filters.Document.ALL,
        bot.handle_document
    ))
    
    # Add error handler
    application.add_error_handler(error_handler)
    
    print("🚀 VCF Tools Bot started!")
    print("📊 MongoDB connected")
    print("Press Ctrl+C to stop.")
    
    # Run the bot
    await application.start()
    await application.updater.start_polling()
    
    # Keep running
    try:
        await asyncio.Event().wait()
    except KeyboardInterrupt:
        print("\n✅ Bot stopped")
    finally:
        await application.stop()
        if mongodb_client:
            mongodb_client.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n✅ Bot stopped")
    except Exception as e:
        print(f"❌ Fatal error: {e}")
        logger.error(f"Fatal error: {e}")